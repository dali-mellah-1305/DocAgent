"""Génère les secrets locaux, au format .env. Usage : python scripts/gen-secrets.py >> .env"""

import secrets

password = secrets.token_hex(24)  # sans caractères à encoder dans l'URI
print()
print("# --- Secrets générés ---")
print(f"DJANGO_SECRET_KEY={secrets.token_urlsafe(48)}")
print(f"JWT_SECRET={secrets.token_urlsafe(48)}")
print(f"MONGO_ROOT_PASSWORD={password}")
print(f"MONGODB_URI=mongodb://docagent:{password}@mongo:27017/?authSource=admin")
