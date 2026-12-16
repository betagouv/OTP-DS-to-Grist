"""
Rechiffre les secrets des configurations d'une instance Scalingo (passage de
l'ancienne clé de chiffrement à la nouvelle).

Usage :
    poe reencrypt --app <instance> --dry-run
    poe reencrypt --app <instance>
    poe reencrypt --app <instance> --verify-new

Les clés sont passées uniquement par l'environnement, jamais en argument de
commande (pour ne pas les laisser dans l'historique shell) :
    ENCRYPTION_KEY_OLD   clé actuellement en vigueur sur l'instance
    ENCRYPTION_KEY_NEW   nouvelle clé, générée par `poe generate-encryption-key`
(`--verify-new` ne requiert que ENCRYPTION_KEY_NEW.)

Procédure complète (backup, mise en maintenance, swap de la variable) :
voir tools/README.md, section `poe reencrypt`.

Seuls des compteurs sont affichés, jamais les valeurs des secrets.
"""

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, make_url
from sqlalchemy.orm import Session

from database.models import OtpConfiguration
from tools.scalingo import database_tunnel, resolve_instance

# Colonnes chiffrées de otp_configurations (voir configuration/config_manager.py)
SECRET_COLUMNS = ("ds_api_token", "grist_api_key")


def backup_needed(dry_run: bool, verify_new: bool) -> bool:
    """Un backup n'est requis qu'en mode écriture (ni dry-run ni verify-new)."""
    return not dry_run and not verify_new


def backup_database(local_url: str, app_name: str) -> Path:
    """
    Sauvegarde la base (pg_dump -Fc) à la racine du projet, avec nom daté.

    Le mot de passe transite par PGPASSWORD, jamais par argv (visible via ps).
    Lève subprocess.CalledProcessError si pg_dump échoue.
    """
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path.cwd() / f"backup_{app_name}_{timestamp}.dump"
    url = make_url(local_url)
    env = os.environ.copy()
    env["PGPASSWORD"] = url.password or ""
    subprocess.run(
        [
            "pg_dump",
            "-Fc",
            "-f",
            str(target),
            url.set(password=None).render_as_string(hide_password=True),
        ],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )

    return target


def reencrypt_all(
    session: Session, old_key: str, new_key: str, dry_run: bool = False
) -> tuple[int, int]:
    """
    Rechiffre chaque secret de `otp_configurations` avec `new_key`.

    Retourne (champs déchiffrables avec l'ancienne clé, champs illisibles).
    En dry-run, rien n'est écrit.
    """
    fernet_old = Fernet(old_key.encode())
    fernet_new = Fernet(new_key.encode())
    readable = unreadable = 0

    for config in session.query(OtpConfiguration).all():
        for column in SECRET_COLUMNS:
            value = getattr(config, column)
            if not value:
                continue
            try:
                plaintext = fernet_old.decrypt(value.encode()).decode()
            except InvalidToken:
                unreadable += 1
                continue

            if not dry_run:
                setattr(config, column, fernet_new.encrypt(plaintext.encode()).decode())
            readable += 1

    if dry_run:
        session.rollback()
    else:
        session.commit()

    return readable, unreadable


def verify_all(session: Session, new_key: str) -> tuple[int, int]:
    """
    Compte les secrets déchiffrables avec `new_key`.

    Retourne (champs déchiffrables, champs illisibles).
    """
    fernet_new = Fernet(new_key.encode())
    readable = unreadable = 0

    for config in session.query(OtpConfiguration).all():
        for column in SECRET_COLUMNS:
            value = getattr(config, column)
            if not value:
                continue
            try:
                fernet_new.decrypt(value.encode())
                readable += 1
            except InvalidToken:
                unreadable += 1

    return readable, unreadable


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--app",
        required=True,
        help="instance (test, prod…) : SCALINGO_<INSTANCE>_APP lu dans .env",
    )
    parser.add_argument("--dry-run", action="store_true", help="vérifie sans écrire")
    parser.add_argument(
        "--verify-new", action="store_true", help="déchiffre avec la nouvelle clé"
    )
    args = parser.parse_args(argv)

    old_key = os.environ.get("ENCRYPTION_KEY_OLD", "")
    new_key = os.environ.get("ENCRYPTION_KEY_NEW", "")

    if args.verify_new:
        if not new_key:
            print("ENCRYPTION_KEY_NEW non définie", file=sys.stderr)
            return 1

    elif not old_key or not new_key:
        print(
            "ENCRYPTION_KEY_OLD et ENCRYPTION_KEY_NEW doivent être définies",
            file=sys.stderr,
        )
        return 1

    elif old_key == new_key:
        print("ENCRYPTION_KEY_OLD et ENCRYPTION_KEY_NEW sont identiques", file=sys.stderr)
        return 1

    instance = resolve_instance(args.app, os.environ)

    # Pas de connect_args read-only ici : contrairement à `inspect`, cet outil écrit.
    with database_tunnel(instance) as url:
        if backup_needed(args.dry_run, args.verify_new):
            try:
                backup_path = backup_database(url, instance.app)
            except subprocess.CalledProcessError as error:
                print(
                    f"échec du backup, aucune modification effectuée : "
                    f"{error.stderr}",
                    file=sys.stderr,
                )
                return 1

            print(
                f"backup : {backup_path.name} "
                f"({backup_path.stat().st_size} o, racine du projet, ignoré par git)"
            )
        engine = create_engine(url)
        with Session(engine) as session:
            if args.verify_new:
                readable, unreadable = verify_all(session, new_key)
                mode = "verify-new"
            else:
                readable, unreadable = reencrypt_all(
                    session, old_key, new_key, dry_run=args.dry_run
                )
                mode = "dry-run" if args.dry_run else "APPLIQUE"

    print(
        f"instance={args.app} champs_lisibles={readable} "
        f"champs_illisibles={unreadable} mode={mode}"
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
