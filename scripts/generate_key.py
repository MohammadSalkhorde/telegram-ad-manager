"""Print a new MASTER_KEY:  python -m scripts.generate_key"""
from cryptography.fernet import Fernet

print(Fernet.generate_key().decode())
