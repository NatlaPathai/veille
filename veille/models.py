from django.conf import settings
from django.db import models
from django.db.models import Q
from django.core.validators import MinValueValidator, MaxValueValidator


class Space(models.Model):
    name = models.CharField('Nom', max_length=120)
    description = models.TextField('Description', blank=True)
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='spaces')
    cron = models.CharField('Calendrier', max_length=100, default='0 8 * * 1')
    timezone = models.CharField('Fuseau horaire', max_length=60, default='Europe/Zurich')
    enabled = models.BooleanField('Collecte automatique', default=True)
    next_run = models.DateTimeField(null=True, blank=True)
    model = models.CharField('Modèle Ollama', max_length=100, blank=True)
    color = models.CharField('Couleur', max_length=7, default='#166f64')
    logo_data = models.TextField(blank=True)
    sender = models.EmailField('Expéditeur Gmail', blank=True)
    gmail_token = models.TextField(blank=True)
    auto_keywords = models.BooleanField('Suggestions de mots-clés', default=True)

    def __str__(self):
        return self.name


class Axis(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='axes')
    name = models.CharField('Nom', max_length=100)
    equation = models.TextField('Équation booléenne', blank=True)
    full_text = models.BooleanField('Inclure le texte intégral de la page', default=False, help_text='Ajoute le contenu principal de la page au titre et à l’extrait RSS. La collecte sera plus lente. Si la page est inaccessible, le résultat de cet axe sera signalé comme non vérifié.')

    def __str__(self):
        return self.name


class Source(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='sources')
    name = models.CharField('Nom', max_length=120)
    url = models.URLField('Adresse RSS', max_length=1500)
    axes = models.ManyToManyField(Axis, blank=True, related_name='sources')
    enabled = models.BooleanField('Active', default=True)
    last_collected = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)
    kind = models.CharField('Type de source', max_length=12, default='rss', choices=[('rss', 'Flux RSS / Atom'), ('web', 'Site sans RSS — nouveaux articles'), ('page', 'Page unique — suivre ses changements')])
    link_selector = models.CharField('Zone des liens (facultatif)', max_length=500, blank=True, help_text='Sélecteur CSS, par exemple main h2 a ou .actualites a. Vide : détection automatique des titres.')
    content_selector = models.CharField('Zone du texte (facultatif)', max_length=500, blank=True, help_text='Sélecteur CSS, par exemple article ou #contenu. Permet de retirer menus et contenus parasites.')
    path_prefix = models.CharField('Chemin des articles (facultatif)', max_length=500, blank=True, help_text='Exemple : /actualites/. Seuls les liens de cette rubrique seront suivis.')
    max_pages = models.PositiveSmallIntegerField('Nombre maximal de pages par collecte', default=15, validators=[MinValueValidator(1), MaxValueValidator(50)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=['space', 'url'], name='source_url_space')]


class Article(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='articles')
    url = models.URLField(max_length=1800)
    title = models.CharField(max_length=600)
    excerpt = models.TextField(blank=True)
    text = models.TextField(blank=True)
    published = models.DateTimeField(null=True, blank=True)
    collected = models.DateTimeField(auto_now_add=True)
    axes = models.ManyToManyField(Axis, blank=True)
    sources = models.ManyToManyField(Source, blank=True)
    keywords = models.CharField(max_length=500, blank=True)
    distributed_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField('Mis à la corbeille le', null=True, blank=True, db_index=True)
    purged_at = models.DateTimeField('Supprimé définitivement le', null=True, blank=True, db_index=True)
    reserved_by = models.ForeignKey('Newsletter', null=True, blank=True, on_delete=models.SET_NULL, related_name='reserved_articles')

    class Meta:
        ordering = ['-collected']
        constraints = [models.UniqueConstraint(fields=['space', 'url'], name='article_url_space')]


class WebSnapshot(models.Model):
    source = models.ForeignKey(Source, on_delete=models.CASCADE, related_name='snapshots')
    url = models.URLField(max_length=1800)
    title = models.CharField(max_length=600)
    digest = models.CharField(max_length=64)
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created', '-pk']
        indexes = [models.Index(fields=['source', 'url', '-created'])]


class FeedEntry(models.Model):
    source = models.ForeignKey(Source, on_delete=models.CASCADE)
    guid = models.CharField(max_length=64)
    article = models.ForeignKey(Article, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'guid'], name='source_guid')]


class Recipient(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='recipients')
    name = models.CharField('Nom', max_length=120, blank=True)
    email = models.EmailField('Adresse e-mail')
    group = models.CharField('Liste', max_length=100, default='Général')
    enabled = models.BooleanField('Actif', default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['space', 'email'], name='recipient_email_space')]

    def __str__(self):
        return f'{self.name} <{self.email}>' if self.name else self.email


class Newsletter(models.Model):
    STATES = [('draft', 'Brouillon'), ('sending', 'Envoi en cours'), ('sent', 'Diffusée'), ('uncertain', 'Envoi à vérifier')]
    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='newsletters')
    title = models.CharField('Titre', max_length=200, default='Nouvelle newsletter')
    subject = models.CharField('Objet du courriel', max_length=200, default='Votre veille')
    intro = models.TextField('Introduction', blank=True)
    recipients = models.ManyToManyField(Recipient, blank=True)
    status = models.CharField(max_length=12, choices=STATES, default='draft')
    version = models.PositiveIntegerField(default=1)
    created = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    archive_html = models.TextField(blank=True)
    recipients_snapshot = models.JSONField(default=list)
    message_id = models.CharField(max_length=255, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ['-created']


class NewsletterItem(models.Model):
    newsletter = models.ForeignKey(Newsletter, on_delete=models.CASCADE, related_name='items')
    article = models.ForeignKey(Article, on_delete=models.PROTECT)
    axis = models.ForeignKey(Axis, null=True, blank=True, on_delete=models.SET_NULL)
    summary = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=0)
    edited = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [models.UniqueConstraint(fields=['newsletter', 'article'], name='newsletter_article')]


class Selection(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    article = models.ForeignKey(Article, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'article'], name='user_selection')]


class Job(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE, related_name='jobs')
    kind = models.CharField(max_length=25)
    object_id = models.PositiveBigIntegerField(null=True)
    status = models.CharField(max_length=15, default='queued')
    detail = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    progress = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created']
        constraints = [models.UniqueConstraint(fields=['space', 'kind', 'object_id'], condition=Q(status__in=['queued', 'running']), name='one_active_job')]


class Installation(models.Model):
    """A fixed primary key serializes first-account setup."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    configured = models.BooleanField(default=False)
