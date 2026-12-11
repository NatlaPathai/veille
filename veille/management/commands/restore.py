import io
import secrets
import tempfile
import zipfile
from pathlib import Path
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import BaseCommand, CommandError, call_command
from veille.models import Space, Job, Newsletter


class Command(BaseCommand):
    help = 'Restaure une sauvegarde sur une installation vierge. Web et worker doivent etre arretes.'

    def add_arguments(self, parser):
        parser.add_argument('archive')

    def handle(self, *args, **options):
        if User.objects.exists() or Space.objects.exists():
            raise CommandError('La restauration exige une base vierge. Aucune donnee existante ne sera ecrasee.')
        with zipfile.ZipFile(options['archive']) as archive:
            if not secrets.compare_digest(archive.read('secret.txt').decode(), settings.SECRET_KEY):
                raise CommandError('Definissez SECRET_KEY avec la valeur du fichier secret.txt de la sauvegarde, puis recommencez.')
            # No extraction of caller-controlled paths.
            fixture = archive.read('data.json')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'restore.json'
            path.write_bytes(fixture)
            call_command('loaddata', str(path), verbosity=0)
        Newsletter.objects.filter(status='sending').update(status='uncertain', error='Installation restauree. Verifiez Gmail avant toute resolution.')
        Job.objects.filter(kind__in=['send', 'test'], status__in=['queued', 'running']).update(status='failed', detail='Envoi non relance apres restauration. Verifiez Gmail.')
        Job.objects.exclude(kind__in=['send', 'test']).filter(status='running').update(status='queued')
        self.stdout.write(self.style.SUCCESS('Restauration terminee. Les envois interrompus necessitent une verification manuelle.'))
