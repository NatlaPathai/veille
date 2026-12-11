from django.core.management import BaseCommand
from django.contrib.auth.models import User
from django.db import transaction
from veille.models import Space, Axis, Source, Article


class Command(BaseCommand):
    help = 'Ajoute un espace de demonstration au compte indique, sans collecte ni envoi.'

    def add_arguments(self, parser):
        parser.add_argument('username')

    @transaction.atomic
    def handle(self, *args, **options):
        user = User.objects.get(username=options['username'])
        space = Space.objects.create(name='Explorations pédagogiques · Démo', description='Exemples fictifs pour découvrir les écrans. Aucune source active et aucun envoi.', enabled=False, auto_keywords=False)
        space.members.add(user)
        a = Axis.objects.create(space=space, name='Pratiques pédagogiques', equation='enseignement OR pédagog*')
        b = Axis.objects.create(space=space, name='Outils et méthodes', equation='outil* OR méthode*')
        source = Source.objects.create(space=space, name='Exemples de démonstration', url='https://example.org/feed', enabled=False)
        source.axes.add(a, b)
        examples = [('Repenser l’évaluation à l’heure des assistants IA', 'Un exemple fictif pour explorer les nouvelles pratiques d’enseignement et discuter des compétences à évaluer.', a), ('Un atelier pour comparer les réponses de plusieurs modèles', 'Une méthode pédagogique fictive pour apprendre à vérifier les réponses et mieux formuler ses questions.', b), ('L’esprit critique au cœur des usages numériques', 'Cet article de démonstration invite les équipes pédagogiques à partager leurs expériences et leurs critères de qualité.', a), ('Construire une veille utile, sans multiplier les outils', 'Un exemple fictif consacré à la sélection de sources, aux équations booléennes et au partage des informations.', b)]
        for i, (title, excerpt, axis) in enumerate(examples):
            article = Article.objects.create(space=space, title=title, excerpt=excerpt, url=f'https://example.org/demo/{i}', keywords='démonstration, pédagogie')
            article.axes.add(axis); article.sources.add(source)
        self.stdout.write(self.style.SUCCESS('Espace de demonstration cree.'))
