import json

from django.core.management.base import BaseCommand

from weather_data.sample import process_sample


class Command(BaseCommand):
    help = "驗證並保存固定合成資料，輸出結構化結果"

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(process_sample(), ensure_ascii=False))
