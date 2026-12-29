import os
from pathlib import Path

import pytest

os.environ.setdefault('JWT_SECRET_KEY', 'test-secret-key-with-at-least-32-bytes')

from app import app, db_connection

ROOT = Path(__file__).resolve().parent.parent
STUDENT = {'nome': 'Ana Reis', 'nif': 200000001, 'data_nascimento': '2004-02-01', 'email': 'ana@example.com',
           'password': 'secret123', 'distrito': 'Coimbra'}


@pytest.fixture
def client():
    connection = db_connection()
    with connection, connection.cursor() as cursor:
        cursor.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public;')
        cursor.execute((ROOT / 'db/schema.sql').read_text(encoding='utf-8'))
        cursor.execute((ROOT / 'db/seed.sql').read_text(encoding='utf-8'))
    connection.close()
    return app.test_client()


def login(client, email, password):
    response = client.put('/dbproj/user', json={'username': email, 'password': password})
    assert response.status_code == 200, response.json
    return {'Authorization': f"Bearer {response.json['results']}"}


@pytest.fixture
def instructor(client):
    return login(client, 'coordinator@example.com', 'demo1234')


@pytest.fixture
def student(client, instructor):
    response = client.post('/dbproj/register/student', json=STUDENT, headers=instructor)
    assert response.status_code == 200, response.json
    return login(client, STUDENT['email'], STUDENT['password'])


def query_one(sql, *params):
    connection = db_connection()
    with connection, connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
    connection.close()
    return row


def test_login_rejects_wrong_password(client):
    response = client.put('/dbproj/user', json={'username': 'coordinator@example.com', 'password': 'wrong'})
    assert response.status_code == 400


def test_routes_require_a_valid_token_and_role(client, student):
    assert client.get('/dbproj/top3').status_code == 401
    assert client.get('/dbproj/top3', headers={'Authorization': 'Bearer invalid'}).status_code == 401
    assert client.get('/dbproj/top3', headers=student).status_code == 401


def test_passwords_are_hashed(client, student):
    stored = query_one('SELECT pessoa_password FROM estudante_contafinanceira WHERE pessoa_nif = %s', STUDENT['nif'])[0]
    assert STUDENT['password'] not in stored


def test_duplicate_student_is_rejected(client, instructor, student):
    assert client.post('/dbproj/register/student', json=STUDENT, headers=instructor).status_code == 400


def test_registered_instructor_can_log_in(client, instructor):
    data = {**STUDENT, 'nif': 100000003, 'email': 'new@example.com', 'instrutor_role': 'assistente'}
    assert client.post('/dbproj/register/instructor', json=data, headers=instructor).status_code == 200
    assert client.get('/dbproj/top3', headers=login(client, 'new@example.com', 'secret123')).status_code == 200


def test_enrollments_charge_the_student_account(client, instructor, student):
    enrollment = {'student_id': STUDENT['nif'], 'date': '2025-09-15'}
    assert client.post('/dbproj/enroll_degree/1', json=enrollment, headers=instructor).status_code == 200
    assert client.post('/dbproj/enroll_activity/1', json={}, headers=student).status_code == 200
    total = query_one('SELECT contafinanceira_valor_total_a_pagar FROM estudante_contafinanceira WHERE pessoa_nif = %s',
                      STUDENT['nif'])[0]
    assert float(total) == 722.0


def test_class_enrollment_checks_edition_and_capacity(client, instructor, student):
    assert client.post('/dbproj/enroll_course_edition/99', json={'classes': [1]}, headers=student).status_code == 400
    assert client.post('/dbproj/enroll_course_edition/1', json={'classes': [1, 2]}, headers=student).status_code == 200

    other = {**STUDENT, 'nif': 200000002, 'email': 'rui@example.com'}
    client.post('/dbproj/register/student', json=other, headers=instructor)
    response = client.post('/dbproj/enroll_course_edition/1', json={'classes': [2]},
                           headers=login(client, other['email'], other['password']))
    assert response.status_code == 400
    assert response.json['errors'] == 'Class 2 is full'


def test_grades_update_average_and_reports(client, instructor, student):
    client.post('/dbproj/enroll_degree/1', json={'student_id': STUDENT['nif'], 'date': '2025-09-15'}, headers=instructor)
    grades = {'period': 'normal', 'grades': [{'student_id': STUDENT['nif'], 'grade': 16}]}
    assert client.post('/dbproj/submit_grades/1', json=grades, headers=instructor).status_code == 200

    details = client.get(f"/dbproj/student_details/{STUDENT['nif']}", headers=student).json['results']
    assert details == [{'course_name': 'Informatics Engineering', 'grade': 16.0}]
    degree = client.get('/dbproj/degree_details/1', headers=instructor).json['results']
    assert (degree['enrolled_count'], degree['approved_count']) == (1, 1)
    assert degree['coordinators'] == [100000001] and degree['assistants'] == [100000002]
    assert client.get('/dbproj/top3', headers=instructor).json['results'][0]['student_name'] == 'Ana Reis'
    assert client.get('/dbproj/top_by_district', headers=instructor).json['results'][0]['district'] == 'Coimbra'
    assert client.get('/dbproj/report', headers=instructor).json['results'] == [
        {'year': 2025, 'month': 9, 'enrollments': 1}]


def test_invalid_grade_is_rejected(client, instructor, student):
    grades = {'period': 'normal', 'grades': [{'student_id': STUDENT['nif'], 'grade': 25}]}
    assert client.post('/dbproj/submit_grades/1', json=grades, headers=instructor).status_code == 400


def test_student_cannot_read_other_students(client, student):
    assert client.get('/dbproj/student_details/999999999', headers=student).status_code == 401


def test_delete_student_removes_all_records(client, instructor, student):
    client.post('/dbproj/enroll_degree/1', json={'student_id': STUDENT['nif'], 'date': '2025-09-15'}, headers=instructor)
    client.post('/dbproj/enroll_course_edition/1', json={'classes': [1]}, headers=student)
    assert client.delete(f"/dbproj/delete_details/{STUDENT['nif']}", headers=instructor).status_code == 200
    assert query_one('SELECT COUNT(*) FROM estudante_contafinanceira')[0] == 0
    assert client.delete(f"/dbproj/delete_details/{STUDENT['nif']}", headers=instructor).status_code == 400
