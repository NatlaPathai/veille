from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path
from veille import views as v

urlpatterns = [
    path('admin/', admin.site.urls),
    path('connexion/', auth.LoginView.as_view(template_name='login.html'), name='login'),
    path('deconnexion/', auth.LogoutView.as_view(), name='logout'),
    path('installation/', v.setup, name='setup'),
    path('', v.spaces, name='spaces'),
    path('s/<int:sid>/', v.articles, name='articles'),
    path('s/<int:sid>/article/<int:pk>/', v.article, name='article'),
    path('s/<int:sid>/articles/supprimer/', v.delete_articles, name='delete_articles'),
    path('s/<int:sid>/corbeille/vider/', v.empty_article_trash, name='empty_trash'),
    path('s/<int:sid>/supprimer/', v.delete_watch_space, name='delete_space'),
    path('s/<int:sid>/article/<int:pk>/supprimer/', v.delete_articles, name='delete_article'),
    path('s/<int:sid>/article/<int:pk>/restaurer/', v.restore_article, name='restore_article'),
    path('s/<int:sid>/selection/', v.selection, name='selection'),
    path('s/<int:sid>/selection/tout/', v.select_all_articles, name='select_all_articles'),
    path('s/<int:sid>/collecter/', v.collect_now, name='collect'),
    path('s/<int:sid>/collecte/etat/', v.collection_status, name='collection_status'),
    path('s/<int:sid>/sources/', v.sources, name='sources'),
    path('s/<int:sid>/sources/<int:pk>/historique/', v.source_history, name='source_history'),
    path('s/<int:sid>/axes/', v.axes, name='axes'),
    path('s/<int:sid>/destinataires/', v.recipients, name='recipients'),
    path('s/<int:sid>/parametres/', v.preferences, name='preferences'),
    path('s/<int:sid>/equipe/', v.team, name='team'),
    path('s/<int:sid>/taches/', v.jobs, name='jobs'),
    path('s/<int:sid>/newsletters/', v.newsletters, name='newsletters'),
    path('s/<int:sid>/newsletters/creer/', v.create_letter, name='create_letter'),
    path('s/<int:sid>/newsletters/<int:pk>/', v.letter, name='letter'),
    path('s/<int:sid>/newsletters/<int:pk>/article/<int:item_id>/', v.edit_item, name='edit_item'),
    path('s/<int:sid>/newsletters/<int:pk>/apercu/', v.preview, name='preview'),
    path('s/<int:sid>/newsletters/<int:pk>/action/', v.letter_action, name='letter_action'),
    path('s/<int:sid>/gmail/', v.gmail_connect, name='gmail_connect'),
    path('gmail/retour/', v.gmail_callback, name='gmail_callback'),
    path('sante/', v.health, name='health'),
]
