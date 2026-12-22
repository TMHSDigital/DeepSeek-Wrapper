import datetime
import os
import smtplib
import re
import logging
import ssl
from contextlib import contextmanager
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any, List

from ..local_access import CODE_FILE
from .base import SettingsRefused, SettingsUnchecked, Tool

logger = logging.getLogger(__name__)


_SEND_VALUES = ("0", "false", "no", "off")
_DRY_RUN_VALUES = ("1", "true", "yes", "on")


def is_dry_run() -> bool:
    """False only when EMAIL_DRY_RUN is explicitly off (false, 0, no or off, in any case).

    Unset, empty or unrecognized values keep the dry run, so a typo or a
    stray comment never turns on real sending.
    """
    value = os.getenv("EMAIL_DRY_RUN", "").strip().lower()
    if value in _SEND_VALUES:
        return False
    if value and value not in _DRY_RUN_VALUES:
        logger.warning("EMAIL_DRY_RUN=%r is not true or false; staying in dry run mode "
                       "(set EMAIL_DRY_RUN=false to send email)", value)
    return True

def explain_mail_error(error: Exception, server: str) -> str:
    """What went wrong on the way to the mail server, in plain words and without any password."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return (f"The mail server {server} could not prove who it is ({error.verify_message}). "
                "The password was not sent. Check the server's name.")
    if isinstance(error, smtplib.SMTPNotSupportedError):
        return (f"The mail server {server} does not offer an encrypted connection on this port, so the "
                "password was not sent. Most servers use port 587 or 465.")
    if isinstance(error, ssl.SSLError):
        return (f"No encrypted connection to the mail server {server} was possible, so the password was not "
                "sent. Check the port: most servers use 587 or 465.")
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return (f"The mail server {server} did not accept the user name or password. Some providers, "
                "such as Gmail, need an app password.")
    if isinstance(error, (OSError, smtplib.SMTPServerDisconnected)) and not isinstance(error, smtplib.SMTPResponseException):
        return f"The mail server {server} could not be reached. Check its name and port."
    return f"The mail server {server} refused the request ({type(error).__name__})."


class EmailTool(Tool[Dict[str, Any]]):
    """Tool for sending emails and managing email templates."""
    
    name = "email"
    settings = {"EMAIL_SMTP_SERVER": False, "EMAIL_SMTP_PORT": False,
                "EMAIL_USERNAME": True, "EMAIL_PASSWORD": True, "EMAIL_ALLOWED_RECIPIENTS": False}
    description = "Send emails and manage email templates"
    parameters = {
        "action": {
            "type": "string",
            "description": "The email action to perform ('send_email', 'send_template_email', 'get_template')",
            "enum": ["send_email", "send_template_email", "get_template"]
        },
        "to": {
            "type": "string",
            "description": "Recipient email address(es), comma-separated for multiple recipients"
        },
        "subject": {
            "type": "string",
            "description": "Email subject line"
        },
        "body": {
            "type": "string",
            "description": "Email body content"
        },
        "cc": {
            "type": "string",
            "description": "Carbon copy recipients (comma-separated)"
        },
        "bcc": {
            "type": "string",
            "description": "Blind carbon copy recipients (comma-separated)"
        },
        "is_html": {
            "type": "boolean",
            "description": "Whether the email body contains HTML formatting",
            "default": False
        },
        "template_name": {
            "type": "string",
            "description": "Name of the email template to use"
        },
        "template_vars": {
            "type": "object",
            "description": "Variables to substitute in the template"
        }
    }
    required_params = ["action"]
    
    def is_configured(self):
        return bool(self.username and self.password)

    def __init__(self, **kwargs):
        """Initialize the email tool with optional configuration.
        
        Args:
            smtp_server: SMTP server address
            smtp_port: SMTP server port
            username: SMTP authentication username
            password: SMTP authentication password
            default_sender: Default sender email address
            template_dir: Directory for email templates
            rate_limit: Maximum number of emails per day
        """
        # Sending is an action, not a lookup: never answer a repeated send
        # from the result cache.
        kwargs.setdefault("use_cache", False)
        super().__init__(**kwargs)
        
        # Get credentials from environment or config
        self.smtp_server = kwargs.get("smtp_server") or os.getenv("EMAIL_SMTP_SERVER", "smtp.gmail.com")
        self.smtp_port = int(kwargs.get("smtp_port") or os.getenv("EMAIL_SMTP_PORT", "587"))
        self.smtp_timeout = float(kwargs.get("smtp_timeout") or 30)
        self.username = kwargs.get("username") or os.getenv("EMAIL_USERNAME")
        self.password = kwargs.get("password") or os.getenv("EMAIL_PASSWORD")
        self.default_sender = kwargs.get("default_sender") or self.username
        # Who mail may go to: the account's own address, and the addresses or
        # "@domain" entries the owner lists.
        allowed = kwargs.get("allowed_recipients")
        if allowed is None:
            allowed = os.getenv("EMAIL_ALLOWED_RECIPIENTS", "")
        if isinstance(allowed, str):
            allowed = [a for a in (x.strip() for x in allowed.split(",")) if a]
        self.allowed_recipients = [a.lower() for a in (self.default_sender, *allowed) if a]
        
        # Template directory
        self.template_dir = kwargs.get("template_dir") or os.getenv("EMAIL_TEMPLATE_DIR", "./email_templates")
        
        # Rate limiting
        self.rate_limit = kwargs.get("rate_limit", 50)  # Default 50 emails per day
        self.sent_count = 0
        self.sent_date = datetime.date.today()  # the day sent_count counts

        
        # Load templates
        self.templates = {}
        self._load_templates()
        
    def get_status(self) -> Dict[str, Any]:
        """The tool's status, with whether it only rehearses sending."""
        return {**super().get_status(), "dry_run": is_dry_run()}

    @contextmanager
    def _signed_in(self):
        """A connection to the mail server, signed in.

        The password is sent only over an encrypted connection to a server
        whose certificate is valid for its name. There is no way to skip
        that; a private certificate authority can be added with SSL_CERT_FILE.
        """
        tls = ssl.create_default_context()
        # Port 465 uses implicit TLS; other ports upgrade with STARTTLS.
        if int(self.smtp_port) == 465:
            connection = smtplib.SMTP_SSL(self.smtp_server, self.smtp_port, timeout=self.smtp_timeout, context=tls)
        else:
            connection = smtplib.SMTP(self.smtp_server, self.smtp_port, timeout=self.smtp_timeout)
        with connection as server:
            if int(self.smtp_port) != 465:
                server.starttls(context=tls)
            server.login(self.username, self.password)
            yield server

    def check_settings(self) -> None:
        """Sign in to the mail server and leave again. No mail is sent."""
        try:
            with self._signed_in():
                pass
        except Exception as e:
            self.logger.warning("The test of the mail account failed (%s)", type(e).__name__)
            message = explain_mail_error(e, self.smtp_server)
            # A server that cannot be reached says nothing about the password.
            unreachable = isinstance(e, OSError) and not isinstance(
                e, (ssl.SSLError, smtplib.SMTPResponseException, smtplib.SMTPNotSupportedError))
            raise (SettingsUnchecked if unreachable else SettingsRefused)(message) from None

    def _load_templates(self):
        """Load email templates from the template directory."""
        if self.template_dir and os.path.exists(self.template_dir):
            try:
                for filename in os.listdir(self.template_dir):
                    if filename.endswith(('.html', '.txt')) and filename != CODE_FILE:
                        name = os.path.splitext(filename)[0]
                        with open(os.path.join(self.template_dir, filename), 'r', encoding='utf-8') as f:
                            self.templates[name] = f.read()
                logger.info(f"Loaded {len(self.templates)} email templates from {self.template_dir}")
            except Exception as e:
                logger.error(f"Error loading email templates: {e}")
        else:
            if self.template_dir:
                logger.warning(f"Email template directory not found: {self.template_dir}")
    
    def is_allowed_recipient(self, email: str) -> bool:
        """True if the address is listed in allowed_recipients, or its @domain is."""
        email = email.strip().lower()
        domain = "@" + email.rsplit("@", 1)[-1]
        return email in self.allowed_recipients or domain in self.allowed_recipients

    def validate_email(self, email: str) -> bool:
        """Validate email address format."""
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return bool(re.match(pattern, email))
    
    def _parse_email_list(self, emails: str) -> List[str]:
        """Parse comma-separated email addresses into a list."""
        if not emails:
            return []
        email_list = [email.strip() for email in emails.split(',')]
        return email_list
    
    def _run(self, **kwargs) -> Dict[str, Any]:
        """Run the email tool with the specified action."""
        action = kwargs.pop('action', 'send_email')
        
        if action == 'send_email':
            result = self._send_email(**kwargs)
        elif action == 'send_template_email':
            result = self._send_template_email(**kwargs)
        elif action == 'get_template':
            result = self._get_template(**kwargs)
        else:
            result = {"status": "error", "message": f"Unknown action: {action}"}
        # Report failures as failures, so Tool.run returns success=False.
        if isinstance(result, dict) and result.get("status") == "error":
            raise RuntimeError(result.get("message") or "Email tool failed")
        return result
    
    def _send_email(self, 
                   to: str, 
                   subject: str = "", 
                   body: str = "", 
                   cc: str = None,
                   bcc: str = None,
                   is_html: bool = False) -> Dict[str, Any]:
        """
        Send an email to the specified recipients.
        
        Args:
            to: Comma-separated recipient email address(es)
            subject: Email subject
            body: Email body content
            cc: Comma-separated carbon copy recipient(s)
            bcc: Comma-separated blind carbon copy recipient(s)
            is_html: Whether the body content is HTML
            
        Returns:
            Dict containing status and message
        """
        # Check for required credentials
        if not self.username or not self.password:
            return {
                "status": "error",
                "message": "Email credentials not configured. Please set EMAIL_USERNAME and EMAIL_PASSWORD environment variables."
            }
        
        # Check rate limit (per day: start counting again on a new day)
        today = datetime.date.today()
        if today != self.sent_date:
            self.sent_date = today
            self.sent_count = 0
        if self.sent_count >= self.rate_limit:
            return {"status": "error", "message": "Daily email limit reached"}
        
        # Parse email addresses
        to_list = self._parse_email_list(to)
        cc_list = self._parse_email_list(cc) if cc else []
        bcc_list = self._parse_email_list(bcc) if bcc else []
        
        # Validate email addresses
        all_recipients = to_list + cc_list + bcc_list
        for email in all_recipients:
            if not self.validate_email(email):
                return {"status": "error", "message": f"Invalid email address: {email}"}
            if not self.is_allowed_recipient(email):
                return {"status": "error",
                        "message": f"Recipient not allowed: {email}. "
                                   "Add it to EMAIL_ALLOWED_RECIPIENTS to send to it."}
        
        # Prepare message
        msg = MIMEMultipart()
        msg['From'] = self.default_sender
        msg['To'] = ', '.join(to_list)
        msg['Subject'] = subject
        
        # Add CC if present
        if cc_list:
            msg['Cc'] = ', '.join(cc_list)
        
        # Attach body
        msg.attach(MIMEText(body, 'html' if is_html else 'plain'))
        
        # Create combined recipient list
        recipients = to_list + cc_list + bcc_list
        
        # Validate that we have at least one recipient
        if not recipients:
            return {"status": "error", "message": "No valid recipients specified"}
            
        # Send email
        try:
            self.logger.info(f"Sending email to {len(recipients)} recipients")
            
            # For safety in development/testing, log but don't actually send
            # REMOVE THIS CONDITION FOR PRODUCTION USE
            if is_dry_run():
                self.logger.info(f"DRY RUN MODE: email to {len(recipients)} recipients not sent")
                return {
                    "status": "success", 
                    "message": "[DRY RUN] Email would be sent successfully",
                    "recipients": recipients,
                    "subject": subject
                }
            
            with self._signed_in() as server:
                # Pass the envelope explicitly: Bcc recipients have no header.
                server.send_message(msg, from_addr=self.default_sender, to_addrs=recipients)
                self.sent_count += 1
                
                self.logger.info(f"Email sent successfully to {len(recipients)} recipients")
                return {
                    "status": "success", 
                    "message": "Email sent successfully",
                    "recipients": recipients,
                    "subject": subject
                }
                
        except Exception as e:
            # Recipient addresses can be part of the SMTP error text; keep them out of the log.
            self.logger.error("Error sending email (%s, SMTP code %s)", type(e).__name__,
                              getattr(e, "smtp_code", "n/a"))
            return {"status": "error", "message": f"The email was not sent. {explain_mail_error(e, self.smtp_server)}"}
    
    def _get_template(self, template_name: str) -> Dict[str, Any]:
        """Get an email template by name."""
        template = self.templates.get(template_name)
        if template:
            return {
                "status": "success",
                "template": template,
                "template_name": template_name
            }
        else:
            available_templates = list(self.templates.keys())
            return {
                "status": "error", 
                "message": f"Template '{template_name}' not found",
                "available_templates": available_templates
            }
    
    def _send_template_email(self, 
                            template_name: str,
                            to: str,
                            subject: str,
                            template_vars: Dict[str, Any] = None,
                            cc: str = None,
                            bcc: str = None,
                            is_html: bool = True) -> Dict[str, Any]:
        """
        Send an email using a template.
        
        Args:
            template_name: Name of the template to use
            to: Comma-separated recipient email address(es)
            subject: Email subject
            template_vars: Variables to substitute in the template
            cc: Comma-separated carbon copy recipient(s)
            bcc: Comma-separated blind carbon copy recipient(s)
            is_html: Whether to treat the template as HTML
            
        Returns:
            Dict containing status and message
        """
        # Get the template
        template = self.templates.get(template_name)
        if not template:
            available_templates = list(self.templates.keys())
            return {
                "status": "error", 
                "message": f"Template '{template_name}' not found",
                "available_templates": available_templates
            }
        
        # Apply template variables
        body = template
        if template_vars:
            for key, value in template_vars.items():
                placeholder = f"{{{{{key}}}}}"
                body = body.replace(placeholder, str(value))
        
        # Send the email with the processed template
        return self._send_email(
            to=to,
            subject=subject,
            body=body,
            cc=cc,
            bcc=bcc,
            is_html=is_html
        )
