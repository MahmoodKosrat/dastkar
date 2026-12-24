"""One row per sign-in (Phase A.5): a token is accepted only while its session has one. Sessions from before have no
row, so everyone signs in again once. It only adds a table; reversing drops it."""

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0016_email_recovery'),
    ]

    operations = [
        migrations.CreateModel(
            name='UserSession',
            fields=[
                ('sid', models.CharField(max_length=32, primary_key=True, serialize=False)),
                ('ref', models.UUIDField(default=uuid.uuid4, unique=True)),
                ('auth_version', models.PositiveIntegerField()),
                ('platform', models.CharField(choices=[('android', 'Android'), ('ios', 'Ios'), ('web', 'Web'), ('unknown', 'Unknown')], default='unknown', max_length=7)),
                ('signed_in_at', models.DateTimeField()),
                ('last_used_at', models.DateTimeField()),
                ('expires_at', models.DateTimeField()),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(('platform__in', ['android', 'ios', 'web', 'unknown'])), name='accounts_session_platform')],
            },
        ),
    ]
