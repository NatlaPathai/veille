import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from croniter import croniter
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import Space, Source, Axis, Recipient, Article
from .boolean import parse, EquationError
from .network import canonical_url


class AccountForm(UserCreationForm):
    email = forms.EmailField(required=False)
    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']


class SpaceForm(forms.ModelForm):
    class Meta:
        model = Space
        fields = ['name', 'description']


class SettingsForm(forms.ModelForm):
    logo = forms.ImageField(label='Logo de la newsletter (PNG ou JPEG)', required=False)
    clear_logo = forms.BooleanField(label='Retirer le logo actuel', required=False)
    frequency = forms.ChoiceField(label='Fréquence', choices=[('daily','Chaque jour'),('weekly','Chaque semaine'),('hours','Toutes les N heures'),('custom','Calendrier avancé')], initial='weekly')
    collection_time = forms.TimeField(label='Heure de collecte', required=False, initial='08:00', widget=forms.TimeInput(format='%H:%M', attrs={'type':'time'}))
    weekday = forms.ChoiceField(label='Jour de la semaine', choices=[('1','Lundi'),('2','Mardi'),('3','Mercredi'),('4','Jeudi'),('5','Vendredi'),('6','Samedi'),('0','Dimanche')], required=False, initial='1')
    interval = forms.ChoiceField(label='Intervalle en heures', choices=[(str(n),str(n)) for n in [1,2,3,4,6,8,12]], required=False, initial='6')
    class Meta:
        model = Space
        fields = ['name', 'description', 'enabled', 'cron', 'timezone', 'model', 'auto_keywords', 'color']
        help_texts = {'cron': 'Ex. 0 8 * * 1 : lundi à 08:00 ; 0 8 * * * : chaque jour à 08:00.', 'model': 'Vide : modèle défini pour l’installation. Le modèle doit être téléchargé dans Ollama.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cron'].required = False
        self.fields['cron'].label = 'Expression du calendrier avancé'
        self.order_fields(['name','description','enabled','frequency','collection_time','weekday','interval','timezone','cron','model','auto_keywords','color','logo','clear_logo'])
        self.initial['frequency'] = 'custom'
        parts = self.instance.cron.split()
        if len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit() and parts[2:4] == ['*','*']:
            self.initial['collection_time'] = f'{int(parts[1]):02}:{int(parts[0]):02}'
            if parts[4] == '*': self.initial['frequency'] = 'daily'
            elif parts[4] in [str(i) for i in range(7)]:
                self.initial['frequency'], self.initial['weekday'] = 'weekly', parts[4]
        elif len(parts) == 5 and parts[0] == '0' and parts[1].startswith('*/') and parts[2:] == ['*','*','*']:
            self.initial['frequency'], self.initial['interval'] = 'hours', parts[1][2:]

    def clean(self):
        data = super().clean()
        freq = data.get('frequency')
        time = data.get('collection_time')
        if freq in ['daily','weekly']:
            if time is None:
                self.add_error('collection_time','Choisissez une heure.')
            elif freq == 'weekly' and not data.get('weekday'):
                self.add_error('weekday','Choisissez un jour.')
            else:
                day = data.get('weekday') if freq == 'weekly' else '*'
                data['cron'] = f'{time.minute} {time.hour} * * {day}'
        elif freq == 'hours':
            if not data.get('interval'): self.add_error('interval','Choisissez un intervalle.')
            else: data['cron'] = f"0 */{data['interval']} * * *"
        return data

    def clean_cron(self):
        value = self.cleaned_data['cron'].strip()
        if self.data.get('frequency') == 'custom' and (len(value.split()) != 5 or not croniter.is_valid(value)):
            raise forms.ValidationError('Indiquez cinq champs valides : minute heure jour mois jour-de-semaine.')
        return value

    def clean_timezone(self):
        value = self.cleaned_data['timezone']
        try: ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError): raise forms.ValidationError('Fuseau inconnu. Exemple : Europe/Zurich.')
        return value

    def clean_color(self):
        value = self.cleaned_data['color']
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value): raise forms.ValidationError('Couleur au format #166f64.')
        return value

    def clean_logo(self):
        logo = self.cleaned_data.get('logo')
        if logo and (logo.size > 1_000_000 or logo.image.format not in ['PNG','JPEG'] or logo.image.width * logo.image.height > 10_000_000):
            raise forms.ValidationError('Choisissez un PNG ou JPEG de moins de 1 Mo et 10 mégapixels.')
        return logo


class SourceForm(forms.ModelForm):
    kind = forms.ChoiceField(label='Type de source', choices=Source._meta.get_field('kind').choices, required=False, initial='rss')
    class Meta:
        model = Source
        fields = ['name', 'kind', 'url', 'axes', 'enabled', 'link_selector', 'content_selector', 'path_prefix', 'max_pages']
        widgets = {'axes': forms.CheckboxSelectMultiple}

    def __init__(self, *args, space, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['axes'].queryset = space.axes.all()
        self.instance.space = space
        self.fields['url'].label = 'Adresse du flux ou de la page'
        self.fields['max_pages'].required = False
        self.fields['max_pages'].widget.attrs['min'] = 1

    def clean_kind(self):
        return self.cleaned_data.get('kind') or 'rss'

    def clean_max_pages(self):
        value = self.cleaned_data.get('max_pages')
        return 15 if value is None else value

    def clean(self):
        data = super().clean()
        import soupsieve
        for field in ['link_selector', 'content_selector']:
            selector = data.get(field, '')
            if selector:
                try: soupsieve.compile(selector)
                except soupsieve.SelectorSyntaxError: self.add_error(field, 'Sélecteur CSS invalide. Exemple : main h2 a ou #contenu.')
        prefix = data.get('path_prefix', '')
        if prefix and (not prefix.startswith('/') or prefix.startswith('//') or '?' in prefix or '#' in prefix):
            self.add_error('path_prefix', 'Indiquez un chemin commençant par /, sans domaine ni paramètres. Exemple : /actualites/.')
        return data

    def clean_url(self):
        try: return canonical_url(self.cleaned_data['url'])
        except ValueError as e: raise forms.ValidationError(str(e))


class AxisForm(forms.ModelForm):
    class Meta:
        model = Axis
        fields = ['name', 'equation', 'full_text']
        help_texts = {'equation': 'AND, OR, NOT, parenthèses, "expression exacte", troncature finale *. Vide : tous les articles de ses sources.'}

    def clean_equation(self):
        value = self.cleaned_data['equation']
        try: parse(value)
        except EquationError as e: raise forms.ValidationError(str(e))
        return value


class RecipientForm(forms.ModelForm):
    class Meta:
        model = Recipient
        fields = ['name', 'email', 'group', 'enabled']

    def __init__(self, *args, space, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.space = space

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()


class ArticleForm(forms.ModelForm):
    class Meta:
        model = Article
        fields = ['title', 'axes', 'keywords']
        widgets = {'axes': forms.CheckboxSelectMultiple}

    def __init__(self, *args, space, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['axes'].queryset = space.axes.all()
