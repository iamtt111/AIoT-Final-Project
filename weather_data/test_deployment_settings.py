"""Minimal deployment configuration checks, without connecting to a database."""

import importlib.util
import os
import tomllib
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class DeploymentSettingsTests(SimpleTestCase):
    def test_vercel_dependencies_match_local_requirements(self):
        root = Path(__file__).resolve().parent.parent
        with (root / "pyproject.toml").open("rb") as source:
            dependencies = tomllib.load(source)["project"]["dependencies"]
        requirements = (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(dependencies), sorted(line for line in requirements if line and not line.startswith("#")))

    def load_settings(self, environment):
        spec = importlib.util.spec_from_file_location("deployment_test_settings", Path(__file__).resolve().parent.parent / "weather_project" / "settings.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, environment, clear=True):
            spec.loader.exec_module(module)
        return module

    def test_vercel_requires_postgres_and_configures_https(self):
        environment = {"VERCEL": "1", "VERCEL_URL": "preview.example.vercel.app", "DJANGO_SECRET_KEY": "test-only-key", "DJANGO_DEBUG": "false", "DATABASE_URL": ""}
        with self.assertRaises(ImproperlyConfigured):
            self.load_settings(environment)
        environment["DATABASE_URL"] = "postgresql://user:password@db.example.test:5432/dbname?sslmode=require"
        settings = self.load_settings(environment)
        self.assertEqual(settings.DATABASES["default"]["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(settings.DATABASES["default"]["OPTIONS"]["sslmode"], "require")
        self.assertIn("preview.example.vercel.app", settings.ALLOWED_HOSTS)
        self.assertIn("https://preview.example.vercel.app", settings.CSRF_TRUSTED_ORIGINS)
        self.assertTrue(settings.SESSION_COOKIE_SECURE)
        environment["DJANGO_DEBUG"] = "true"
        with self.assertRaises(ImproperlyConfigured):
            self.load_settings(environment)
