import flask
import logging
import os
import psycopg2
import jwt
from datetime import datetime, timedelta, timezone
from functools import wraps
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

app = flask.Flask(__name__)
app.config['JWT_SECRET_KEY'] = os.environ['JWT_SECRET_KEY']

StatusCodes = {
    'success': 200,
    'api_error': 400,
    'internal_error': 500,
    'unauthorized': 401
}

logger = logging.getLogger('api_logger')
logger.setLevel(logging.DEBUG)
ch = logging.StreamHandler()
ch.setLevel(logging.DEBUG)
formatter = logging.Formatter('%(asctime)s [%(levelname)s]:  %(message)s', '%H:%M:%S')
ch.setFormatter(formatter)
logger.addHandler(ch)

@app.after_request
def apply_status_code(response):
    body = response.get_json(silent=True) if response.is_json else None
    if isinstance(body, dict) and isinstance(body.get('status'), int):
        response.status_code = body['status']
    return response

@app.errorhandler(HTTPException)
def handle_http_error(error):
    return flask.jsonify({'status': error.code, 'errors': error.description, 'results': None}), error.code

@app.errorhandler(psycopg2.IntegrityError)
@app.errorhandler(psycopg2.DataError)
@app.errorhandler(psycopg2.errors.RaiseException)
def handle_invalid_data(error):
    logger.warning(f'Request rejected by the database: {error}')
    return flask.jsonify({'status': StatusCodes['api_error'], 'errors': error.diag.message_primary, 'results': None})

def db_connection():
    try:
        return psycopg2.connect(
            user=os.environ.get('DB_USER', 'aulaspl'),
            password=os.environ.get('DB_PASSWORD', 'aulaspl'),
            host=os.environ.get('DB_HOST', 'localhost'),
            port=os.environ.get('DB_PORT', '5432'),
            database=os.environ.get('DB_NAME', 'gestaouniversidade')
        )
    except Exception as e:
        logger.error(f'Database connection error: {e}')
        return None

def generate_token(user_id, username, role):
    try:
        if role not in ['student', 'instructor']:
            raise ValueError('Invalid role specified. Must be student or instructor.')

        payload = {
            'exp': datetime.now(timezone.utc) + timedelta(hours=1),
            'iat': datetime.now(timezone.utc),
            'sub': str(user_id),
            'username': username,
            'role': role
        }
        token = jwt.encode(payload, app.config['JWT_SECRET_KEY'], algorithm='HS256')
        return token if isinstance(token, str) else token.decode('utf-8')
    except Exception as e:
        logger.error(f'Error generating token: {str(e)}')
        return None

def token_required(role=None):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            token = None
            auth_header = flask.request.headers.get('Authorization')
            if auth_header:
                try:
                    parts = auth_header.split()
                    # Suporta "Bearer <token>" ou só "<token>"
                    token = parts[1] if len(parts) == 2 and parts[0].lower() == 'bearer' else parts[0]
                except IndexError:
                    logger.error('Invalid Authorization header format')
                    return flask.jsonify({
                        'status': StatusCodes['unauthorized'],
                        'errors': 'Invalid token format. Use: Bearer <token> or just the token',
                        'results': None
                    })
            if not token:
                logger.error('No token provided')
                return flask.jsonify({
                    'status': StatusCodes['unauthorized'],
                    'errors': 'Token is missing! Add Authorization: Bearer <token> header',
                    'results': None
                })
            try:
                if isinstance(token, bytes):
                    token = token.decode('utf-8')
                data = jwt.decode(token, app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
                current_user = {
                    'user_id': int(data['sub']),
                    'username': data.get('username'),
                    'role': data.get('role')
                }
                if role and current_user['role'] != role:
                    logger.warning(f"Access denied. User role '{current_user['role']}' does not match required role '{role}'")
                    return flask.jsonify({
                        'status': StatusCodes['unauthorized'],
                        'errors': f"Access denied for role '{current_user['role']}'",
                        'results': None
                    })
                flask.g.current_user = current_user
            except jwt.ExpiredSignatureError:
                logger.error('Token has expired')
                return flask.jsonify({
                    'status': StatusCodes['unauthorized'],
                    'errors': 'Token has expired',
                    'results': None
                })
            except jwt.InvalidTokenError as e:
                logger.error(f'Invalid token error: {str(e)}')
                return flask.jsonify({
                    'status': StatusCodes['unauthorized'],
                    'errors': f'Invalid token: {str(e)}',
                    'results': None
                })
            except Exception as e:
                logger.error(f'Unexpected error during token verification: {str(e)}')
                return flask.jsonify({
                    'status': StatusCodes['unauthorized'],
                    'errors': f'Token verification failed',
                    'results': None
                })
            return f(*args, **kwargs)
        return decorated
    return decorator

@app.route('/dbproj/user', methods=['PUT'])
def login_user():
    logger.info('PUT /dbproj/user - login attempt')
    data = flask.request.get_json()
    username = data.get('username')
    password = data.get('password')
    if not username or not password:
        logger.warning('Username or password missing in login request')
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Username and password are required', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})
    cur = conn.cursor()

    try:
        cur.execute('SELECT pessoa_nif, pessoa_password, pessoa_nome FROM estudante_contafinanceira WHERE pessoa_email = %s', (username,))
        row = cur.fetchone()
        if not row:
            cur.execute('SELECT pessoa_nif, pessoa_password, pessoa_nome FROM instrutor WHERE pessoa_email = %s', (username,))
            row = cur.fetchone()
            if not row:
                logger.warning(f'User not found for email: {username}')
                return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'User not found', 'results': None})

        user_nif, stored_password, nome = row

        if not check_password_hash(stored_password, password):
            logger.warning(f'Invalid password attempt for user {user_nif}')
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Invalid password', 'results': None})

        cur.execute('SELECT 1 FROM intrutorcordenador WHERE instrutor_pessoa_nif = %s', (user_nif,))
        if cur.fetchone():
            role = 'instructor'
        else:
            cur.execute('SELECT 1 FROM instrutorassistente WHERE instrutor_pessoa_nif = %s', (user_nif,))
            if cur.fetchone():
                role = 'instructor'
            else:
                cur.execute('SELECT 1 FROM estudante_contafinanceira WHERE pessoa_nif = %s', (user_nif,))
                if cur.fetchone():
                    role = 'student'
                else:
                    role = None

        if not role:
            logger.error(f'Role not defined for user {user_nif}')
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'User role not defined', 'results': None})

        token = generate_token(user_nif, nome, role)
        if not token:
            logger.error('Token generation failed')
            return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Token generation failed', 'results': None})

        logger.info(f'User {user_nif} logged in with role {role}')
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': token})

    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        raise
    except Exception as error:
        logger.error(f'PUT /dbproj/user - error: {error}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

@app.route('/dbproj/register/student', methods=['POST'])
@token_required(role='instructor')
def register_student():
    data = flask.request.get_json()
    nome = data.get('nome')
    nif = data.get('nif')
    data_nascimento = data.get('data_nascimento')
    email = data.get('email')
    password = data.get('password')
    distrito = data.get('distrito')

    if not all([nome, nif, data_nascimento, email, password, distrito]):
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'All fields are required', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        # Verificar duplicidade de email ou nif
        cur.execute('SELECT 1 FROM estudante_contafinanceira WHERE pessoa_nif = %s OR pessoa_email = %s', (nif, email))
        if cur.fetchone():
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'NIF or Email already registered', 'results': None})

        cur.execute(
            '''
            INSERT INTO estudante_contafinanceira (
                pessoa_nif, pessoa_nome, pessoa_data_nascimento, pessoa_email, pessoa_password,
                distrito, contafinanceira_account_id, contafinanceira_valor_total_a_pagar, media
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''',
            (nif, nome, data_nascimento, email, generate_password_hash(password), distrito, nif, 0, 0.0)
        )
        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Student {nome} registered successfully'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as error:
        conn.rollback()
        logger.error(f'POST /dbproj/register/student - error: {error}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()
        
@app.route('/dbproj/register/instructor', methods=['POST'])
@token_required(role='instructor')
def register_instructor():
    data = flask.request.get_json()
    nome = data.get('nome')
    nif = data.get('nif')
    data_nascimento = data.get('data_nascimento')
    email = data.get('email')
    password = data.get('password')
    role = data.get('instrutor_role')

    if not all([nome, nif, data_nascimento, email, password, role]):
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'All fields including role are required', 'results': None})

    if role not in ['assistente', 'coordenador']:
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Instructor role must be assistente or coordenador', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        # Verificar duplicidade
        cur.execute('SELECT 1 FROM instrutor WHERE pessoa_nif = %s OR pessoa_email = %s', (nif, email))
        if cur.fetchone():
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'NIF or Email already registered', 'results': None})

        cur.execute(
            '''
            INSERT INTO instrutor (
                pessoa_nif, pessoa_nome, pessoa_data_nascimento, pessoa_email, pessoa_password
            ) VALUES (%s, %s, %s, %s, %s)
            ''',
            (nif, nome, data_nascimento, email, generate_password_hash(password))
        )
        if role == 'assistente':
            cur.execute('INSERT INTO instrutorassistente (instrutor_pessoa_nif) VALUES (%s)', (nif,))
        else:
            cur.execute('INSERT INTO intrutorcordenador (instrutor_pessoa_nif) VALUES (%s)', (nif,))
        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Instructor {nome} ({role}) registered successfully'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as error:
        conn.rollback()
        logger.error(f'POST /dbproj/register/instructor - error: {error}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

@app.route('/dbproj/enroll_degree/<int:degree_id>', methods=['POST'])
@token_required(role='instructor')
def enroll_degree(degree_id):
    current_user = flask.g.current_user
    data = flask.request.get_json()
    student_id = data.get('student_id')
    date = data.get('date')

    if not student_id or not date:
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Student ID and date are required', 'results': None})


    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('SELECT nome FROM curso WHERE id_curso = %s', (degree_id,))
        course = cur.fetchone()
        if not course:
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Degree not found', 'results': None})
        nome_curso = course[0]

        cur.execute(
            '''
            INSERT INTO inscricao (
                student_id, nome_curso, estado_matricula, data_inscricao, curso_id_curso, estudante_contafinanceira_pessoa_nif
            ) VALUES (%s, %s, %s, %s, %s, %s)
            ''',
            (student_id, nome_curso, 'pendente', date, degree_id, student_id)
        )
        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Student {student_id} enrolled in degree {degree_id}'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as error:
        conn.rollback()
        logger.error(f'POST /dbproj/enroll_degree/{degree_id} - error: {error}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

        
@app.route('/dbproj/enroll_activity/<int:activity_id>', methods=['POST'])
@token_required(role='student')
def enroll_activity(activity_id):
    current_user = flask.g.current_user
    data = flask.request.get_json()
    student_id = data.get('student_id', current_user['user_id'])  # se não fornecer, assume user logado

    if int(student_id) != current_user['user_id']:
        return flask.jsonify({'status': StatusCodes['unauthorized'], 'errors': 'You can only enroll yourself', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('INSERT INTO estudante_contafinanceira_atividadeextra (estudante_contafinanceira_pessoa_nif, atividadeextra_id_atividade) VALUES (%s, %s)',
                    (student_id, activity_id))
        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Student {student_id} enrolled in activity {activity_id}'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f'POST /dbproj/enroll_activity/{activity_id} - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()
        
@app.route('/dbproj/enroll_course_edition/<int:course_edition_id>', methods=['POST'])
@token_required(role='student')
def enroll_course_edition(course_edition_id):
    current_user = flask.g.current_user
    data = flask.request.get_json()
    classes = data.get('classes', [])
    student_id = data.get('student_id', current_user['user_id'])

    if not classes:
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'At least one class ID is required', 'results': None})

    if int(student_id) != current_user['user_id']:
        return flask.jsonify({'status': StatusCodes['unauthorized'], 'errors': 'You can only enroll yourself', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('SELECT id_turma FROM turma WHERE cadeira_id_cadeira = %s', (course_edition_id,))
        available_classes = {row[0] for row in cur.fetchall()}
        invalid_classes = [class_id for class_id in classes if class_id not in available_classes]
        if invalid_classes:
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': f'Classes {invalid_classes} do not belong to course edition {course_edition_id}', 'results': None})

        for class_id in classes:
            cur.execute(
                'INSERT INTO turma_aluno (id_turma, pessoa_nif) VALUES (%s, %s)',
                (class_id, student_id)
            )
        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Enrolled student {student_id} in course edition {course_edition_id} with classes {classes}'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f'POST /dbproj/enroll_course_edition/{course_edition_id} - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()
        
@app.route('/dbproj/submit_grades/<int:course_edition_id>', methods=['POST'])
@token_required(role='instructor')
def submit_grades(course_edition_id):
    current_user = flask.g.current_user
    data = flask.request.get_json()
    period = data.get('period')
    grades = data.get('grades', [])

    if not period or not grades:
        return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Evaluation period and grades are required', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        for g in grades:
            student_id = g.get('student_id')
            grade = g.get('grade')
            if student_id is None or grade is None:
                continue

            # Verifica se já existe a nota para essa cadeira, estudante e período
            cur.execute('''
                SELECT 1 FROM nota 
                WHERE cadeira_id_cadeira = %s AND estudante_contafinanceira_pessoa_nif = %s AND periodo_avaliacao = %s
            ''', (course_edition_id, student_id, period))
            exists = cur.fetchone()

            if exists:
                # Atualiza a nota existente
                cur.execute('''
                    UPDATE nota
                    SET nota = %s
                    WHERE cadeira_id_cadeira = %s AND estudante_contafinanceira_pessoa_nif = %s AND periodo_avaliacao = %s
                ''', (grade, course_edition_id, student_id, period))
            else:
                # Insere nova nota
                cur.execute('''
                    INSERT INTO nota (nota, periodo_avaliacao, cadeira_id_cadeira, estudante_contafinanceira_pessoa_nif)
                    VALUES (%s, %s, %s, %s)
                ''', (grade, period, course_edition_id, student_id))

            # Obter a média do estudante por cada período
            cur.execute('''
                SELECT periodo_avaliacao, AVG(nota) as media_periodo
                FROM nota
                WHERE estudante_contafinanceira_pessoa_nif = %s
                GROUP BY periodo_avaliacao
            ''', (student_id,))

            medias = cur.fetchall()  # lista de tuplas (periodo_avaliacao, media_periodo)

            # Encontrar a melhor média entre os períodos
            melhor_media = max(media for _, media in medias) if medias else 0.0

            # Atualizar a média do estudante com a melhor média encontrada
            cur.execute(
                'UPDATE estudante_contafinanceira SET media = %s WHERE pessoa_nif = %s',
                (melhor_media, student_id)
            )

        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Grades submitted for course edition {course_edition_id} period {period}'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f'POST /dbproj/submit_grades/{course_edition_id} - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

        
@app.route('/dbproj/student_details/<int:student_id>', methods=['GET'])
@token_required()
def student_details(student_id):
    current_user = flask.g.current_user
    if current_user['role'] == 'student' and current_user['user_id'] != student_id:
        return flask.jsonify({'status': StatusCodes['unauthorized'], 'errors': 'Cannot view other student details', 'results': None})

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute(
            '''
            SELECT nome_curso, media
            FROM inscricao
            JOIN estudante_contafinanceira ON estudante_contafinanceira.pessoa_nif = inscricao.estudante_contafinanceira_pessoa_nif
            WHERE estudante_contafinanceira_pessoa_nif = %s
            ''',
            (student_id,)
        )
        rows = cur.fetchall()
        result = [{'course_name': row[0], 'grade': row[1]} for row in rows]
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': result})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        raise
    except Exception as e:
        logger.error(f'GET /dbproj/student_details/{student_id} - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()
        
@app.route('/dbproj/degree_details/<int:degree_id>', methods=['GET'])
@token_required(role='instructor')
def degree_details(degree_id):
    current_user = flask.g.current_user
    
    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('SELECT nome, ano FROM curso WHERE id_curso = %s', (degree_id,))
        course = cur.fetchone()
        if not course:
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Degree not found', 'results': None})
        course_name, year = course

        cur.execute('SELECT COUNT(*) FROM inscricao WHERE curso_id_curso = %s', (degree_id,))
        enrolled_count = cur.fetchone()[0]

        cur.execute('''
            SELECT COUNT(*)
            FROM inscricao
            JOIN estudante_contafinanceira ON estudante_contafinanceira.pessoa_nif = inscricao.estudante_contafinanceira_pessoa_nif
            WHERE curso_id_curso = %s AND media >= 10
        ''', (degree_id,))
        approved_count = cur.fetchone()[0]

        cur.execute('''
            SELECT DISTINCT intrutorcordenador_instrutor_pessoa_nif
            FROM cadeira
            JOIN curso_cadeira ON curso_cadeira.cadeira_id_cadeira = cadeira.id_cadeira
            WHERE curso_id_curso = %s
        ''', (degree_id,))
        coordinators = [row[0] for row in cur.fetchall()]

        cur.execute('''
            SELECT DISTINCT instrutorassistente_instrutor_pessoa_nif
            FROM instrutorassistente_cadeira
            JOIN curso_cadeira USING (cadeira_id_cadeira)
            WHERE curso_id_curso = %s
        ''', (degree_id,))
        assistants = [row[0] for row in cur.fetchall()]

        result = {
            'degree_name': course_name,
            'degree_year': year,
            'enrolled_count': enrolled_count,
            'approved_count': approved_count,
            'coordinators': coordinators,
            'assistants': assistants
        }
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': result})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        raise
    except Exception as e:
        logger.error(f'GET /dbproj/degree_details/{degree_id} - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

@app.route('/dbproj/top3', methods=['GET'])
@token_required(role='instructor')
def top3_students():
    current_user = flask.g.current_user
    
    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('SELECT pessoa_nome, media FROM estudante_contafinanceira ORDER BY media DESC, pessoa_nome LIMIT 3')
        rows = cur.fetchall()
        top_students = [{'student_name': name, 'average_grade': avg} for (name, avg) in rows]
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': top_students})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        raise
    except Exception as e:
        logger.error(f'GET /dbproj/top3 - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

@app.route('/dbproj/top_by_district', methods=['GET'])
@token_required(role='instructor')
def top_by_district():
    current_user = flask.g.current_user
    
    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('SELECT distrito, pessoa_nome, media FROM estudante_contafinanceira')
        rows = cur.fetchall()
        district_top = {}
        for district, name, media in rows:
            if district not in district_top or media > district_top[district]['average_grade']:
                district_top[district] = {'student_name': name, 'average_grade': media}
        result_list = [{'district': d, **info} for d, info in district_top.items()]
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': result_list})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        raise
    except Exception as e:
        logger.error(f'GET /dbproj/top_by_district - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

@app.route('/dbproj/report', methods=['GET'])
@token_required(role='instructor')
def monthly_report():
    current_user = flask.g.current_user

    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        cur.execute('SELECT EXTRACT(YEAR FROM data_inscricao) AS year, EXTRACT(MONTH FROM data_inscricao) AS month, COUNT(*) FROM inscricao GROUP BY year, month ORDER BY year, month')
        rows = cur.fetchall()
        report = [{'year': int(year), 'month': int(month), 'enrollments': count} for year, month, count in rows]
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': report})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        raise
    except Exception as e:
        logger.error(f'GET /dbproj/report - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()
@app.route('/dbproj/delete_details/<int:student_id>', methods=['DELETE'])
@token_required(role='instructor')
def delete_student(student_id):
    conn = db_connection()
    if conn is None:
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Database connection error', 'results': None})

    cur = conn.cursor()
    try:
        
        cur.execute('DELETE FROM nota WHERE estudante_contafinanceira_pessoa_nif = %s', (student_id,))
        cur.execute('DELETE FROM turma_aluno WHERE pessoa_nif = %s', (student_id,))
        cur.execute('DELETE FROM propina WHERE estudante_contafinanceira_pessoa_nif = %s', (student_id,))
        cur.execute('DELETE FROM inscricao WHERE estudante_contafinanceira_pessoa_nif = %s', (student_id,))
        cur.execute('DELETE FROM estudante_contafinanceira_atividadeextra WHERE estudante_contafinanceira_pessoa_nif = %s', (student_id,))
        cur.execute('DELETE FROM estudante_contafinanceira WHERE pessoa_nif = %s', (student_id,))
        if cur.rowcount == 0:
            conn.rollback()
            return flask.jsonify({'status': StatusCodes['api_error'], 'errors': 'Student not found', 'results': None})
        conn.commit()
        return flask.jsonify({'status': StatusCodes['success'], 'errors': None, 'results': f'Student {student_id} deleted'})
    except (psycopg2.IntegrityError, psycopg2.DataError, psycopg2.errors.RaiseException):
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f'DELETE /dbproj/delete_details/{student_id} - error: {e}')
        return flask.jsonify({'status': StatusCodes['internal_error'], 'errors': 'Internal server error', 'results': None})
    finally:
        conn.close()

if __name__ == '__main__':
    app.run(host=os.environ.get('API_HOST', '127.0.0.1'), port=int(os.environ.get('API_PORT', '8080')), threaded=True)
