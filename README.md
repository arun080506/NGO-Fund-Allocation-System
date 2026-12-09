# NGO Financial Management System

Django application for donor accounts, project funding, expenses, approvals, and public financial transparency. There is no command that creates demo accounts or sample transactions. The existing local SQLite database is preserved for development; production must use a separately provisioned PostgreSQL database.

## Local development

1. Install Python 3.12 or newer (Django 6 supports Python 3.12–3.14) and create a virtual environment.

   ```powershell
   py -3.12 -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item .env.example .env
   ```

2. Keep `DJANGO_DEBUG=true` in the local `.env`. Configure a local secret key, then create the database schema and first administrator:

   ```powershell
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver
   ```

3. Visit `http://127.0.0.1:8000/`. Donors can register at `/accounts/register/donor/`; NGO applications are reviewed by the administrator at `/admin/`.

On a fresh database, create the first admin interactively with `createsuperuser`; do not reuse its password elsewhere. Existing local SQLite accounts/data are not automatically deleted.

## Payments

Online donations use Razorpay Checkout. The server creates each Razorpay order and keeps the donation pending until a signed payment response or a verified Razorpay webhook confirms capture. Never mark payments as received manually based only on the browser redirect.

Configure these environment variables with Razorpay **test** credentials first:

```text
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=
RAZORPAY_WEBHOOK_SECRET=
```

In the Razorpay dashboard, configure a webhook at `https://<your-domain>/api/payments/razorpay/webhook/` for `payment.captured` and `payment.failed`. Use the webhook signing secret, not the API key secret. Verify test payments and webhook delivery before switching to live credentials.

## Deploying to Vercel

Vercel Functions have an ephemeral filesystem. Before deploying, provision:

- A persistent PostgreSQL database.
- A private S3-compatible object-storage bucket for user uploads and receipts.
- An SMTP account if the deployment needs to send email.
- Razorpay account credentials and a configured webhook for live payments.

Set the following Vercel **Production** environment variables. Keep secret values in Vercel's environment settings; never commit them.

| Variable | Purpose |
| --- | --- |
| `DJANGO_DEBUG` | Set to `false`. |
| `DJANGO_SECRET_KEY` | Unique, high-entropy Django secret. Generate with `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`. |
| `ALLOWED_HOSTS` | Comma-separated exact production hostnames, including the assigned `*.vercel.app` hostname if used. |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated full HTTPS origins, e.g. `https://ngo.example.org,https://your-project.vercel.app`. |
| `DATABASE_URL` | PostgreSQL connection URL from the managed database provider. Use its SSL-enabled URL. |
| `MEDIA_STORAGE_BUCKET` | Private S3-compatible bucket name. |
| `MEDIA_STORAGE_REGION` | Bucket region. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Restricted credentials for the media bucket. |
| `MEDIA_STORAGE_ENDPOINT_URL` | Optional S3-compatible endpoint (for example, an R2 endpoint). |
| `MEDIA_STORAGE_ADDRESSING_STYLE` | Optional; use `path` for providers that require path-style bucket addressing. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | SMTP delivery settings. |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Razorpay live credentials and webhook signing secret. |
| `NGO_NAME`, `NGO_EMAIL`, `NGO_PHONE`, `NGO_ADDRESS` | Organization details used by the deployment. |

Production startup requires `NGO_NAME` and `NGO_EMAIL`; set these to the real organization details rather than relying on local-development branding.

Deploy the repository root (the directory containing `manage.py`) as a Django project. Vercel detects the WSGI application and collects static files. Set the environment variables before deployment. Then pull the production environment locally and apply migrations/create the first admin against the production database:

```powershell
vercel env pull .env --environment production
python manage.py migrate
python manage.py createsuperuser
```

Do not upload the local SQLite database to Vercel. All application data must live in PostgreSQL; uploads use the configured persistent bucket. Review Django's production checks with `python manage.py check --deploy` using the production environment before enabling public traffic.

The public transparency page re-queries current totals and active project metrics every 15 seconds. It uses short polling rather than persistent WebSocket connections, which is suitable for Vercel Functions.

## Run tests

```powershell
$env:DJANGO_DEBUG = "true"
python manage.py test
```
