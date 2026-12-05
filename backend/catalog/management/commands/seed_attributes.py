from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.attribute_seed import ATTRIBUTES
from catalog.attributes import _key_conflict
from catalog.models import AttributeDefinition as D, AttributeOption as O, Category


class Command(BaseCommand):
    help = (
        "Adds the initial product attribute definitions that are missing, found by category slug "
        "and key. Existing definitions (even renamed, deactivated or archived) are never edited, "
        "reactivated or restored. Run seed_catalog first."
    )

    def handle(self, *args, **options):
        made, conflicts = 0, []
        with transaction.atomic():  # all or nothing
            for slug, rows in ATTRIBUTES.items():
                category = Category.objects.filter(slug=slug).first()
                if category is None:
                    raise CommandError(f"Category '{slug}' does not exist: run seed_catalog first.")
                for order, (key, kind, required, unit, (en, ckb, ar), choices, *limits) in enumerate(rows):
                    if D.objects.filter(category=category, key=key).exists():
                        continue  # present (even renamed, inactive or archived): left alone
                    if _key_conflict(key, category_id=category.pk):
                        conflicts.append(f"'{key}' in '{slug}' clashes with an attribute that applies to the same products")
                        continue
                    low, high = limits[0] if limits else (None, None)
                    d = D.objects.create(
                        category=category, key=key, type=kind, is_required=required, unit=unit,
                        min_value=low, max_value=high, label_en=en, label_ckb=ckb, label_ar=ar,
                        display_order=order, is_active=True,
                    )  # fmt: skip
                    for n, (okey, oen, ockb, oar) in enumerate(choices):
                        O.objects.create(definition=d, key=okey, label_en=oen, label_ckb=ockb, label_ar=oar, display_order=n)
                    made += 1
            if conflicts:
                raise CommandError("Nothing was changed. Resolve these clashes first:\n- " + "\n- ".join(conflicts))
        self.stdout.write(f"Created {made} attribute definitions.")
