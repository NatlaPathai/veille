from django.contrib import admin
from .models import Space, Axis, Source, Article, Recipient, Newsletter, Job

for model in [Space, Axis, Source, Article, Recipient, Newsletter, Job]:
    admin.site.register(model)
