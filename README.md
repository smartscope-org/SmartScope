# Welcome to SmartScope

For information about installation and usage, please visit the official [documentation website](https://docs.smartscope.org)


# Citing SmartScope

[Bouvette, Huang et al. eLife 2022;11:e80047](https://doi.org/10.7554/eLife.80047)

# Docker basic installation

To avoid file permission issues, you should perform these steps as the user that will run the smartscope software.

### 1. Download the minimal configuration files.

```ShellSession
wget docs.smartscope.org/downloads/SmartScopeInstallation.tar.gz --no-check-certificate
tar -xvf SmartScopeInstallation.tar.gz 
cd SmartScope
```

The directory contains 5 files that can be divided in 3 categories:

Docker files:

- `docker-compose.yml`: Main file for the docker environment. Should not need to be changed.
- `smartscope.yml`: Simpler version of the docker-compose.yml to add additional settings. This one needs to be changed.

Configuration:

- `database.conf`: Contains the configuration for the database connections to share between smartscope and the database.
- `smartscope.conf`: Contains the configuration that is unique to smartscope.

Script:

- `smartscope.sh`: Used to start and stop the smartsocpe software.


### 2. Create a directory on your SerialEM computer where SmartScope will save data and a storage area for smartscope.

```ShellSession
mkdir /mnt/serialemComputer/smartscope
mkdir /mnt/nas/smartscope
```


### 3. Edit the `smartscope.yml` file to add your microscope path and the paths that you just created.

```yaml
version: "3"
services:
smartscope:
    image: ghcr.io/niehs/smartscope:0.8-rc.2  
    user: ${UID}:${GID}
    volumes: 
    # - /home/ubuntu/SmartScope/:/opt/smartscope/
    ######## ADD YOUR MAIN DATA LOCATION ##########
    - /mnt/nas/smartscope/:/mnt/data/
    # Example:
    # - /nfs/data/:/mnt/data/
    ######## ADD YOUR MICROSCOPES #########
    # The synthax from the microscope volumes is as follows:
    # - /path/to/where/serialem/will/write/files/:/mnt/your_scope_name_here/
    - /mnt/serialemComputer/smartscope/:/mnt/myscope1/
    # Example:
    # - /mnt/gatan_Raid_X/smartscope/:/mnt/arctica/
```

*Note You can add multiple microscopes to the same SmartScope installation. Simply add an additional entry to the volumes section.*

### 4. *(Optional)* Edit the configuration files to your needs.

Detailed information about the environment variables can be found in the official documentation

### 5. Start SmartScope

The first start will download all the container images and is expected to last a few minutes.

```ShellSession
./smartscope.sh start

#Outputs should look like this
Starting smartscope
[+] Running 5/5
⠿ Network installation_smartscopenet  Created      0.0s
⠿ Container installation-cache-1      Started      0.7s
⠿ Container smartscope-db             Started      0.6s
⠿ Container smartscope                Started      1.0s
⠿ Container installation-nginx-1      Started      1.4s
```

### 6. Log in to the web interface with the initial admin account.

You should now be able to access the smartscope interface at [http://localhost:48000](http://localhost:48000/).

The initial account is `admin` with password `smartscope`. 

### 7. The installation is done!
    
There is a few more set up steps to do in SerialEM and in the web portal to get up and running.


# SmartScope single sign-on (SSO).
SSO is implemented with the django-allauth library, which supports many identity providers (IdPs).
To keep the configuration uniform, all providers are set up with allauth's `openid_connect` provider.

## Prerequisites

Most IdPs accept only:

1. HTTPS redirect URIs, or
2. HTTP redirect URIs for `localhost`.

You can therefore test SSO over HTTP on `localhost` (for example, through an SSH tunnel), but a production setup needs HTTPS:

- Request a domain name and a TLS certificate for it.
- Mount the certificate directory into the nginx container: `./certs:/opt/certs:ro`.
- Add your domain to `ALLOWED_HOSTS`.
- Set the environment variable `USE_SSL=true`.
- Register the application with your IdP using the redirect URI
  `https://<domain>[:port]/accounts/oidc/<provider-id>/login/callback/`.
- Follow the SSO setup steps below.

## SSO setup

### 1. Enable SSO

Set the environment variable `SSO_ENABLED=true`.
This adds `allauth`, `allauth.account`, `allauth.socialaccount` and the `openid_connect` provider to Django's installed apps, and enables the `/accounts/` URLs.

OR manually install the package

    uv pip install "django-allauth[socialaccount]"

### 2. Run migrations

If `AUTO_MIGRATION=false`, run the migrations manually:

    python ./Smartscope/bin/manage.py migrate

Enabling allauth adds new database tables (`account_*`, `socialaccount_*` and, if not already present, `django_site`), so a migration is required after step 1.

### 3. Configure the provider in the admin page

Before this step, register the application with your IdP and note the client ID, the client secret and the issuer (discovery) URL.

**Sites:** optionally rename `example.com` (for example to `smartscope`). The name is only a label.

**Social applications:** add a new application and fill in the fields:

| Field | Value |
|---|---|
| Provider | OpenID Connect |
| Provider ID | Lowercase identifier; it becomes part of the callback URL (`/accounts/oidc/<provider-id>/...`) |
| Name | Button label shown to users on the login page |
| Client id | Issued when you register the application |
| Secret key | Issued when you register the application |
| Settings | JSON, see below |
| Sites | Move your site to "Chosen sites" |

Example (Microsoft Entra ID):

| Field | Value |
|---|---|
| Provider | OpenID Connect |
| Provider ID | `azure` |
| Name | Entra ID |
| Client id | `xxxxx-xxxx-xxxx-xxx` |
| Secret key | `yyyyyy-yyy-yyyyyy-yy` |
| Settings | see below |
| Sites | your site under "Chosen sites" |

    {
      "server_url": "https://login.microsoftonline.com/<tenant-id>/v2.0",
      "token_auth_method": "client_secret_basic",
      "match_by_name": "preferred_username",
      "roles_claim": "roles",
      "staff_roles": ["Staff"]
    }

Settings keys:

- `server_url` (required): the IdP's issuer URL. allauth appends `/.well-known/openid-configuration` and reads the discovery document to find all other endpoints. The full discovery URL also works.
- `token_auth_method` (optional): how the client secret is sent to the IdP. If omitted, allauth picks it from the discovery document (`client_secret_basic` when supported, otherwise `client_secret_post`). Set it only if your IdP requires a specific method.
- `match_by_name` (optional, SmartScope): the claim used as the username, default `preferred_username`. The part before `@` is used, in lowercase.
- `roles_claim` and `staff_roles` (optional, SmartScope): if the IdP sends roles (as Entra ID app roles do), users with one of `staff_roles` get `is_staff` and are added to all groups. If omitted, staff status is managed manually in the admin.

## How login works

Both SSO and local username/password login are available.
On SSO login, the adapter's `pre_social_login` hook checks whether a SmartScope user with the same username already exists. If so, the IdP identity is linked to that user; otherwise allauth creates a new user.
Staff status is updated from the IdP roles on every SSO login.
Logout ends the SmartScope session only; the user stays signed in at the IdP.