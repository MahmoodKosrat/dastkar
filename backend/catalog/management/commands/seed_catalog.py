from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import Category, Subcategory, normalise
from catalog.seed_data import CATEGORIES


LANGUAGES = (('English', 'en'), ('Kurdish', 'ckb'), ('Arabic', 'ar'))


class Command(BaseCommand):
    help = (
        "Adds the initial categories and subcategories that are missing. Records are "
        "identified by their slug, which never changes, so renamed records are found "
        "and left alone. Nothing existing is edited, reactivated or restored."
    )

    def handle(self, *args, **options):
        problems, made = [], [0, 0]
        try:
            with transaction.atomic():  # all or nothing
                for position, ((slug, *names, icon), children) in enumerate(CATEGORIES):
                    parent = self._add(Category, {}, position, slug, names, problems, made, 0, icon=icon)
                    if parent is None:
                        continue
                    for child_position, (child_slug, *child_names) in enumerate(children):
                        self._add(
                            Subcategory, {"category": parent}, child_position,
                            child_slug, child_names, problems, made, 1,
                        )  # fmt: skip
                if problems:
                    raise CommandError(
                        "Nothing was changed. Resolve these clashes first:\n- "
                        + "\n- ".join(problems)
                    )
        except CommandError:
            raise
        self.stdout.write(f"Created {made[0]} categories and {made[1]} subcategories.")

    def _add(self, model, scope, position, slug, names, problems, made, level, **extra):
        """The record with this slug (existing or new), or None if it clashes."""
        rows = model.objects.filter(**scope)
        existing = rows.filter(slug=slug).first()
        if existing:
            return existing
        label = f"{'subcategory' if level else 'category'} '{slug}'"
        taken = [
            f"{label}: the {language} name '{name}' is already used by '{other.slug}'"
            for (language, code), name in zip(LANGUAGES, names)
            for other in rows.filter(**{f"name_{code}__iexact": normalise(name)})
        ]
        if taken:
            problems.extend(taken)
            return None
        made[level] += 1
        en, ckb, ar = names
        return model.objects.create(
            slug=slug, name_en=en, name_ckb=ckb, name_ar=ar, is_active=True,
            display_order=position, **scope, **extra,
        )  # fmt: skip
