from setuptools import setup, find_packages

setup(
    name="deepseek-wrapper",
    version="0.1.1",
    description="Python wrapper for DeepSeek LLM API (local and remote)",
    author="TM Hospitality Strategies",
    author_email="email@info.com",
    url="https://github.com/TMHSDigital/deepseek-wrapper",
    packages=find_packages(where="src"),
    package_dir={"": "src"},
    include_package_data=True,
    install_requires=[
        "httpx>=0.27.0",
        "python-dotenv>=1.0.1",
        "pytz>=2024.1",
        "requests>=2.32.0",
    ],
    extras_require={
        # Web UI: uvicorn deepseek_wrapper.web:app
        "web": [
            "fastapi>=0.110.0",
            "uvicorn[standard]>=0.29.0",
            "jinja2>=3.1.2",
            "markdown>=3.4.0",
            "python-multipart>=0.0.6",
            "itsdangerous>=2.1.2",
        ],
        # Text extraction from uploaded PDF and Word files
        "files": [
            "PyPDF2>=3.0.0",
            "python-docx>=1.1.0",
        ],
        "dev": [
            "pytest>=8.0.0",
            "pytest-asyncio>=0.23.0",
            "pytest-cov>=5.0.0",
            "pre-commit>=3.0.0",
        ],
    },
    python_requires=">=3.9",
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: Apache Software License",
        "Operating System :: OS Independent",
    ],
) 