from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Custom user so a second player's account can be added later without a rebuild."""
