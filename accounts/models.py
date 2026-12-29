from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    """Creates and finds users by email address. There is no username."""

    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        """Lowercase the whole address, so one person can't register twice
        with different capitals (architecture 4.16)."""
        return (email or '').strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize_email(email))

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError('An email address is required.')
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if extra_fields['is_staff'] is not True:
            raise ValueError('A superuser must have is_staff=True.')
        if extra_fields['is_superuser'] is not True:
            raise ValueError('A superuser must have is_superuser=True.')
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """A customer or staff account that logs in with an email address."""

    username = None
    email = models.EmailField('email address', unique=True)
    # When the customer followed the link in the verification email.
    # Empty until then, and the account works either way (4.16).
    email_verified_at = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        permissions = [
            ('deactivate_account',
             'Can deactivate or reactivate a customer account'),
        ]

    def __str__(self):
        return self.email

    @property
    def email_verified(self):
        return self.email_verified_at is not None


class Profile(models.Model):
    """What an account holds beyond logging in: its membership (4.5).
    Made with the account, by a signal, so signing up is one form
    (4.16)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE,
                                related_name='profile')
    membership_tier = models.ForeignKey(
        'membership.MembershipTier', on_delete=models.PROTECT,
        related_name='profiles', null=True, blank=True,
    )
    membership_expires_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f'Profile of {self.user}'

    def current_tier(self, now=None):
        """The tier while the membership lasts, or None. Valid means the
        expiry is still ahead, never a staff judgement (4.5)."""
        now = now or timezone.now()
        if (self.membership_tier_id and self.membership_expires_at
                and self.membership_expires_at > now):
            return self.membership_tier
        return None


# The address can't receive mail: .invalid is reserved for exactly that.
SYSTEM_USER_EMAIL = 'system@regal-cinema.invalid'


def get_system_user():
    """The seeded, inactive account named as the actor on audit entries
    and refunds the site makes on its own (4.9). It has no usable
    password, so nobody can log in as it."""
    return User.objects.get(email=SYSTEM_USER_EMAIL)
