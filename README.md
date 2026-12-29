# University Management API

REST API for a university, with students, instructors, degrees, classes, grades and tuition. Built with Flask and PostgreSQL by **Eduardo Navega** and **Francisco Martins** for the Databases course at the University of Coimbra (2024/25). Code comments are in Portuguese.

- JWT authentication with separate permissions for students and instructors, and hashed passwords
- Database triggers that charge tuition and activity fees and enforce class capacity
- Transactions with rollback and parameterised queries
- Reports: top 3 students, best student per district and enrollments per month

## Data model

```mermaid
erDiagram
    Turma }o--|{ Sala : acontece
    Pessoa ||--o| Instrutor : "is a"
    Pessoa ||--o| Estudante : "is a"
    Instrutor ||--o| IntrutorCordenador : "is a"
    Instrutor ||--o| InstrutorAssistente : "is a"
    ADM ||--|{ Pessoa : regista
    Estudante ||--|{ Inscricao : realiza
    Curso }|--|{ Cadeira : tem
    InstrutorAssistente }o--o{ Cadeira : auxilia
    IntrutorCordenador ||--o{ Cadeira : coordena
    Estudante ||--|| ContaFinanceira : possui
    ContaFinanceira ||--|{ Taxa : tem
    Taxa }|--|| AtividadeExtra : paga
    Estudante ||--o{ Propina : paga
    Propina }o--|{ ContaFinanceira : tem
    Turma }|--|| Cadeira : tem
    Curso ||--o{ Inscricao : inscreve
    Estudante ||--o{ Nota : tem
    Cadeira ||--|{ Nota : tem
    Estudante }o--o{ AtividadeExtra : pratica
```

The full model, with attributes, is in `docs/data-model.onda.json`, exported from the ONDA modelling tool. The [course report](docs/report.pt.pdf) is in Portuguese.

## Run

Requires Python 3.10+ and Docker.

```bash
docker compose up -d
pip install -r requirements.txt
export JWT_SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
python app.py
```

The API listens on `http://127.0.0.1:8080`. Without Docker, run `db/schema.sql` and `db/seed.sql` on your own PostgreSQL and set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD`.

The demo instructor is `coordinator@example.com` with the password `demo1234`:

```bash
curl -X PUT http://127.0.0.1:8080/dbproj/user -H "Content-Type: application/json" -d '{"username": "coordinator@example.com", "password": "demo1234"}'
```

Send the returned token in the `Authorization: Bearer <token>` header of the other requests.

## Endpoints

| Method | Path | Role |
|---|---|---|
| PUT | `/dbproj/user` | Public, returns the token |
| POST | `/dbproj/register/student` | Instructor |
| POST | `/dbproj/register/instructor` | Instructor |
| POST | `/dbproj/enroll_degree/<degree_id>` | Instructor |
| POST | `/dbproj/enroll_activity/<activity_id>` | Student |
| POST | `/dbproj/enroll_course_edition/<course_edition_id>` | Student |
| POST | `/dbproj/submit_grades/<course_edition_id>` | Instructor |
| GET | `/dbproj/student_details/<student_id>` | Instructor, or the student |
| GET | `/dbproj/degree_details/<degree_id>` | Instructor |
| GET | `/dbproj/top3` | Instructor |
| GET | `/dbproj/top_by_district` | Instructor |
| GET | `/dbproj/report` | Instructor |
| DELETE | `/dbproj/delete_details/<student_id>` | Instructor |

## Tests

The tests recreate the `public` schema, so use them only on a development database.

```bash
pip install -r requirements-dev.txt
pytest
```
