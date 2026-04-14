from setuptools import setup, find_packages

setup(
    name="kernel_tuner",
    version="0.1.0",
    package_dir={"": "src"},
    packages=find_packages(where="src"),
    install_requires=[
        # Add your project dependencies here
        "gym",
        "numpy",
        "paramiko",
        "openai",
    ],
    python_requires=">=3.8",
)
