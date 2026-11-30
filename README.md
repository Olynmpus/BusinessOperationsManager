# Business Operations Manager

**Author:** Jorge Mejia  
**Status:** Active Development  
**Technology:** Python 3.11, Streamlit, SQLAlchemy, SQLite / SQLCipher

## Overview

Business Operations Manager is a locally operated business administration application designed to support the management of business information, clients, engagements, participants, payments and operational activities.

The application provides a central interface for managing business operations, with an emphasis on data security, controlled access and structured record keeping.

It is built using Python and Streamlit, with SQLAlchemy for database operations and Alembic for database schema migrations.

## Features

### Business management
- Business profile and configuration.
- Centralised business administration interface.

### Client management
- Client records and contact information.
- Client-related operational records.
- Structured client management services.

### Engagement management
- Create and manage engagements.
- Manage engagement participants.
- Record participant payments.
- Track engagement-related information.

### Security and access management
- User authentication.
- Password hashing using Argon2.
- Role-based permissions.
- User and role administration.
- Session management.
- Audit service foundation.

### Database management
- SQLAlchemy data models.
- Alembic database migrations.
- SQLCipher database encryption support.
- Separate application data storage outside the source repository.

## Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python 3.11 |
| User interface | Streamlit |
| Database ORM | SQLAlchemy |
| Database migrations | Alembic |
| Database encryption | SQLCipher |
| Password security | Argon2 |
| Key management | Windows Credential Manager |
| Key derivation | HKDF-SHA256 |
| Testing | Pytest |
| Data handling | Pandas |

## Application Architecture

The project uses a modular structure to separate the user interface, business logic, database operations and security functionality.

```text
BusinessOperationsManager/
│
├── app.py
├── alembic.ini
├── requirements.txt
├── .gitignore
│
├── config/
│   ├── permissions.py
│   └── settings.py
│
├── migrations/
│   └── versions/
│
├── src/
│   ├── app_bootstrap.py
│   │
│   ├── database/
│   │   ├── connection.py
│   │   ├── models.py
│   │   └── session.py
│   │
│   ├── security/
│   │   ├── auth_service.py
│   │   ├── key_manager.py
│   │   ├── client_service.py
│   │   ├── business_service.py
│   │   └── engagement_service.py
│   │
│   └── ui/
│       ├── business_profile.py
│       ├── clients.py
│       ├── engagements.py
│       └── security_admin.py
│
└── tests/
```

## Installation

The application is currently developed and tested on Windows using Python 3.11.

### 1. Clone the repository

```powershell
git clone https://github.com/Olynmpus/BusinessOperationsManager.git
cd BusinessOperationsManager
```

### 2. Create a virtual environment

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Run the application

```powershell
streamlit run app.py
```

Database initialisation and migration requirements should be checked before connecting an existing production environment.

## Data Security and Privacy

Security and separation of application code from business data are important design considerations.

The application is designed with the following protections:

- Database encryption support through SQLCipher.
- Encryption key storage using Windows Credential Manager.
- Purpose-specific encryption keys derived using HKDF-SHA256.
- Password hashing using Argon2.
- Role-based access control.
- Separation of application source code and local business data.

### Local data storage

Application data is configured to be stored under the Windows user's local application data directory:

```text
%LOCALAPPDATA%\BusinessOperationsManager
```

Database files and backups are excluded from Git through `.gitignore`.

**The GitHub repository contains application source code, configuration, migration scripts and automated tests. It is not intended to store production databases, encryption keys, client records or private business information.**

## Testing

The project uses Pytest for automated testing.

Run the complete test suite:

```powershell
python -m pytest
```

The initial repository release was committed after a successful test run of:

**247 tests passed.**

## Database Migrations

Alembic is used to manage database schema changes.

Migration scripts are maintained in:

```text
migrations/versions/
```

Migrations should be reviewed and tested before being applied to an existing production database.

Never assume that a code update requires an immediate production database migration. Back up and verify the database before any approved schema change.

## Development Status

Business Operations Manager is an actively developed project.

The current implementation includes:

- Business profile management.
- Client management.
- Engagement management.
- Participant payment records.
- Authentication and security services.
- Permission and role management.
- Database migration infrastructure.
- Automated tests.

Further development will focus on improving operational workflows, application usability, reporting and overall business management functionality.

## Author

**Jorge Mejia**

Business Operations Manager is an independently developed software project.

## Repository

[GitHub – BusinessOperationsManager](https://github.com/Olynmpus/BusinessOperationsManager)
