INSERT INTO instrutor VALUES
    (100000001, 'Demo Coordinator', '1975-04-12', 'coordinator@example.com', 'scrypt:32768:8:1$4gnuN6jktyhH43pa$64d868d39daa8537a9111499dd2a3600960dc562a4358b3f8896cb28d6f87b0cbd9109aac260ab3d448a1493687c7bb78eb54269cd6c1ffbcb0cd6d2293b5a8f'),
    (100000002, 'Demo Assistant', '1988-09-30', 'assistant@example.com', 'scrypt:32768:8:1$4gnuN6jktyhH43pa$64d868d39daa8537a9111499dd2a3600960dc562a4358b3f8896cb28d6f87b0cbd9109aac260ab3d448a1493687c7bb78eb54269cd6c1ffbcb0cd6d2293b5a8f');
INSERT INTO intrutorcordenador VALUES (100000001);
INSERT INTO instrutorassistente VALUES (100000002);
INSERT INTO curso VALUES (1, 'Informatics Engineering', 'Mathematics A', 2025, 697.00);
INSERT INTO cadeira VALUES (1, 'Databases', '2nd semester', 2, 100000001);
INSERT INTO curso_cadeira VALUES (1, 1);
INSERT INTO instrutorassistente_cadeira VALUES (100000002, 1);
INSERT INTO sala VALUES ('C.1', 40, 'Department of Informatics Engineering');
INSERT INTO turma (id_turma, horario, data_inicio, data_fim, capacidade, cadeira_id_cadeira) VALUES
    (1, 'Monday 09:00-11:00', '2026-02-02', '2026-05-29', 30, 1),
    (2, 'Tuesday 14:00-16:00', '2026-02-02', '2026-05-29', 1, 1);
SELECT setval(pg_get_serial_sequence('turma', 'id_turma'), 2);
INSERT INTO turma_sala VALUES (1, 'C.1'), (2, 'C.1');
INSERT INTO taxa VALUES (1, 25.00);
INSERT INTO atividadeextra VALUES (1, 'Chess club', 'Thursday 18:00-20:00', 1);
