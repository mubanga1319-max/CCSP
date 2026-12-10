"""Show which screens and messages still need translating."""
from django.core.management.base import BaseCommand

from cases.texts import TEXTS, missing_translations


class Command(BaseCommand):
    help = "List untranslated texts for each language."

    def add_arguments(self, parser):
        parser.add_argument("--export", metavar="LANG", help="Print the English texts still missing for LANG, ready to translate")

    def handle(self, *args, **options):
        missing = missing_translations()
        if options["export"]:
            for key in missing.get(options["export"], []):
                self.stdout.write(f'    "{key}": "",  # EN: {TEXTS["en"][key]!r}')
            return
        total = len(TEXTS["en"])
        for lang, keys in missing.items():
            done = total - len(keys)
            self.stdout.write(f"{lang}: {done}/{total} translated")
