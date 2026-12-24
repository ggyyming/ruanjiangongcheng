"""Run explicitly with run.py for one module or manage.py after integration."""

from inspect import signature

from django.test import SimpleTestCase
from django.urls import reverse

from classroom.models import Work


class SharedContractTests(SimpleTestCase):
    def test_version_fields(self):
        from submissions.models import DocumentVersion
        from submissions.testing import create_test_version

        fields = DocumentVersion._meta
        self.assertIs(fields.get_field("work").related_model, Work)
        self.assertEqual(fields.get_field("number").name, "number")
        self.assertEqual(fields.get_field("segments").get_internal_type(), "JSONField")
        signature(create_test_version).bind(work=None, number=1, segments=[])

    def test_review_signatures(self):
        from reviews import services

        signature(services.start_review).bind(version_id=1)
        signature(services.review_status).bind(version_id=1)
        signature(services.review_summary).bind(work_id=1)

    def test_console_signatures(self):
        from test_console import api

        signature(api.can_submit).bind(user=None, group=None)
        signature(api.can_read).bind(user=None, work=None)
        signature(api.can_review).bind(user=None, work=None)
        signature(api.audit).bind(
            None, action="download", object_type="version", object_id=1, outcome="denied"
        )

    def test_routes(self):
        self.assertEqual(reverse("test_console:index"), "/test-console/")
        self.assertEqual(reverse("test_console:exit"), "/test-console/exit/")
        routes = [
            ("submissions:upload", "group_id", "/submissions/groups/7/upload/"),
            ("submissions:history", "work_id", "/submissions/works/7/"),
            ("submissions:detail", "version_id", "/submissions/versions/7/"),
            ("submissions:download", "version_id", "/submissions/versions/7/download/"),
            ("reviews:detail", "version_id", "/reviews/versions/7/"),
            ("reviews:retry", "version_id", "/reviews/versions/7/retry/"),
            ("reviews:decide", "issue_id", "/reviews/issues/7/decide/"),
            ("reviews:resolve", "issue_id", "/reviews/issues/7/resolve/"),
        ]
        for name, key, url in routes:
            with self.subTest(name=name):
                self.assertEqual(reverse(name, kwargs={key: 7}), url)
