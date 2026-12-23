from setuptools import find_packages, setup

setup(
    name="deepseek-wrapper",
    version="0.5.0",
    description="Python wrapper for DeepSeek LLM API (local and remote)",
    author="TMHSDigital",
    url="https://github.com/TMHSDigital/deepseek-wrapper",
    packages=find_packages(where="src"),
    package_dir={"": "src"},
    # The web UI's templates and static files are data of deepseek_wrapper,
    # not packages of their own; list them here so every install ships them.
    package_data={"deepseek_wrapper": ["templates/*.html", "static/*"]},
    install_requires=[
        "httpx>=0.27.0",
        "python-dotenv>=1.0.1",
        "pytz>=2024.1",
        "requests>=2.33.0",
    ],
    extras_require={
        # Web UI: uvicorn deepseek_wrapper.web:app
        "web": [
            "fastapi>=0.110.0",
            # Minimums: the first releases with the security fixes the web UI needs.
            "starlette>=1.3.1",
            "uvicorn[standard]>=0.29.0",
            "jinja2>=3.1.2",
            "markdown>=3.8.1",
            "python-multipart>=0.0.31",
            "itsdangerous>=2.1.2",
        ],
        # Text extraction from uploaded PDF and Word files
        "files": [
            "pypdf>=4.0.0",
            "python-docx>=1.1.0",
        ],
        "dev": [
            "pytest>=8.0.0",
            "pytest-asyncio>=0.23.0",
            "pytest-cov>=5.0.0",
            "pre-commit>=3.0.0",
            # Certificates for the fake mail server in the tests
            "cryptography>=42.0.0",
        ],
    },
    entry_points={
        "console_scripts": ["deepseek-wrapper=deepseek_wrapper.__main__:main"],
    },
    python_requires=">=3.10",
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: Apache Software License",
        "Operating System :: OS Independent",
    ],
)
