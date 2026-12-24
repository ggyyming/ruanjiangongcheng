from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("classroom", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="DocumentVersion",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("number", models.PositiveIntegerField()),
                ("segments", models.JSONField()),
                ("work", models.ForeignKey(on_delete=models.PROTECT, to="classroom.work")),
            ],
        ),
    ]
