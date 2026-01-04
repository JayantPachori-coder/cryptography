import os
import subprocess
import sys

packages = [
    "Flask==2.2.5",
    "requests==2.31.0",
    "cryptography==41.0.4",
    "numpy==1.26.0",
    "pandas==2.1.1",
    "scikit-learn==1.4.2",
    "joblib==1.3.2"
]

print("\n📦 Installing required packages...\n")

for pkg in packages:
    print(f"➡ Installing {pkg} ...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
    except subprocess.CalledProcessError:
        print(f"❌ Failed to install {pkg}\n")

print("\n✅ Installation script completed.\n")
