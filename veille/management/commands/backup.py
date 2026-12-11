"""Portable logical backup. Tokens and password hashes are sensitive."""
import json
import zipfile
from pathlib import Path
from django.conf import settings
from django.core.management import BaseCommand, call_command
from django.db import connection


class Command(BaseCommand):
    help = 'Sauvegarde les donnees et la cle de chiffrement. Suspendre web/worker pendant la sauvegarde.'

    def add_arguments(self, parser):
        parser.add_argument('destination')

    def handle(self, *args, **options):
        import io
        data = io.StringIO()
        call_command('dumpdata', 'auth.user', 'veille', 'auth.group', natural_foreign=True, natural_primary=True, stdout=data)
        with zipfile.ZipFile(options['destination'], 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('data.json', data.getvalue())
            archive.writestr('secret.txt', settings.SECRET_KEY)
            archive.writestr('README.txt', 'Sauvegarde sensible : contient comptes, destinataires et cle de chiffrement Gmail. Restaurer sur une base vierge avec la meme SECRET_KEY. Voir README.md.\n')
        self.stdout.write(self.style.SUCCESS('Sauvegarde creee. Conservez-la dans un emplacement protege.'))
