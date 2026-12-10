from setuptools import find_packages, setup

setup(
    name="deepseek-wrapper",
    version="0.1.0",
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
    python_requires=">=3.8",
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: Apache Software License",
        "Operating System :: OS Independent",
    ],
)
