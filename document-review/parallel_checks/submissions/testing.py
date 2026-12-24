from .models import DocumentVersion


def create_test_version(work, number, segments):
    return DocumentVersion.objects.create(work=work, number=number, segments=segments)
