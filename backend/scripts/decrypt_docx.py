"""
Déchiffre en lot les fichiers .docx protégés par mot de passe.

Un .docx chiffré est en réalité un conteneur OLE (pas un vrai zip Office), que
Docling ne sait pas lire → 0 chunk extrait → document absent de Qdrant.

Ce script :
  1. détecte les .docx réellement chiffrés (les autres sont laissés tels quels) ;
  2. les déchiffre avec le mot de passe fourni ;
  3. sauvegarde l'original chiffré dans `documents/_encrypted_backup/` ;
  4. remplace le fichier en place par sa version déchiffrée (lisible par Docling).

Le mot de passe N'EST PAS stocké dans le code : il est lu depuis la variable
d'environnement `DOCX_DECRYPT_PASSWORD` (chargée depuis un `.env` non versionné).
On peut aussi le passer en argument CLI pour un usage ponctuel.

Usage :
    # via .env / variable d'environnement (recommandé)
    DOCX_DECRYPT_PASSWORD=... python -m backend.scripts.decrypt_docx
    # dossier explicite + mot de passe ponctuel en argument
    python -m backend.scripts.decrypt_docx <dossier> <mdp>
"""
import os
import shutil
import sys
import zipfile
from pathlib import Path

import msoffcrypto
from dotenv import load_dotenv

# Charge un éventuel .env (non versionné) pour y trouver DOCX_DECRYPT_PASSWORD.
load_dotenv()

DEFAULT_FOLDER = "documents"
PASSWORD_ENV_VAR = "DOCX_DECRYPT_PASSWORD"


def is_encrypted(path: Path) -> bool:
    """True si le .docx est un conteneur OLE chiffré.

    Un .docx normal est un zip → msoffcrypto.OfficeFile lève une erreur en
    tentant de lire la structure OLE → on en déduit qu'il n'est PAS chiffré.
    """
    try:
        with open(path, "rb") as f:
            return msoffcrypto.OfficeFile(f).is_encrypted()
    except Exception:
        return False


def decrypt_file(path: Path, password: str, backup_dir: Path) -> bool:
    """Déchiffre `path` en place. Retourne True si OK, False si échec (mdp ?)."""
    tmp = path.with_suffix(path.suffix + ".decrypted.tmp")
    try:
        with open(path, "rb") as fin:
            office = msoffcrypto.OfficeFile(fin)
            office.load_key(password=password)
            with open(tmp, "wb") as fout:
                office.decrypt(fout)
    except Exception as e:
        tmp.unlink(missing_ok=True)
        print(f"   ❌ Échec déchiffrement (mot de passe incorrect ?) : {e}")
        return False

    # Vérifier que le résultat est bien un .docx valide (zip Office)
    if not zipfile.is_zipfile(tmp):
        tmp.unlink(missing_ok=True)
        print("   ❌ Le fichier déchiffré n'est pas un .docx valide — annulé.")
        return False

    # Sauvegarder l'original chiffré puis remplacer en place
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup_dir / path.name)
    tmp.replace(path)
    return True


def main(folder: str, password: str) -> None:
    docs_dir = Path(folder).resolve()
    backup_dir = docs_dir / "_encrypted_backup"

    docx_files = sorted(docs_dir.glob("*.docx"))
    if not docx_files:
        print(f"⚠️  Aucun .docx trouvé dans {docs_dir}")
        return

    print(f"\n📂 {len(docx_files)} fichier(s) .docx dans {docs_dir}\n")

    encrypted, plain, ok, failed = [], [], [], []
    for path in docx_files:
        if is_encrypted(path):
            encrypted.append(path)
        else:
            plain.append(path)

    print(f"🔒 Chiffrés  : {len(encrypted)}")
    print(f"🔓 En clair  : {len(plain)} (laissés tels quels)\n")

    for path in encrypted:
        print(f"🔑 Déchiffrement : {path.name}")
        if decrypt_file(path, password, backup_dir):
            print("   ✅ OK — original sauvegardé dans _encrypted_backup/")
            ok.append(path)
        else:
            failed.append(path)

    print("\n" + "─" * 70)
    print(f"📊 BILAN : {len(ok)} déchiffré(s) | {len(failed)} échec(s) | "
          f"{len(plain)} déjà en clair")
    if failed:
        print("\n⚠️  Fichiers en échec (mot de passe différent ?) :")
        for p in failed:
            print(f"   - {p.name}")
    if ok:
        print("\n👉 Prochaine étape : relancer l'ingestion")
        print("   python -m backend.src.services.ingestion")


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_FOLDER
    # Priorité : argument CLI ponctuel > variable d'environnement. Jamais de
    # secret en dur dans le code.
    password = sys.argv[2] if len(sys.argv) > 2 else os.environ.get(PASSWORD_ENV_VAR)
    if not password:
        print(
            f"❌ Aucun mot de passe fourni. Définissez la variable "
            f"d'environnement {PASSWORD_ENV_VAR} (ex. dans un fichier .env "
            f"non versionné) ou passez-le en argument :\n"
            f"   python -m backend.scripts.decrypt_docx <dossier> <mdp>"
        )
        sys.exit(1)
    main(folder, password)
