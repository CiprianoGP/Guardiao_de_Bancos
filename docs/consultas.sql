-- Consultas úteis no banco de metadados do Guardião (SQLite: dados/guardiao.db).
-- Abra com:  sqlite3 dados/guardiao.db   (ou qualquer visualizador de SQLite)
-- Os horários estão em UTC.

-- 1) Qual é, hoje, o último backup RESTAURÁVEL de cada banco?
SELECT a.nome, MAX(e.finalizado_em) AS ultimo_restauravel, e.tamanho_bytes
  FROM alvos a
  LEFT JOIN execucoes e ON e.alvo_id = a.id AND e.status = 'SUCESSO'
 GROUP BY a.id
 ORDER BY a.nome;

-- 2) Taxa de sucesso dos últimos 30 dias, por banco
SELECT a.nome,
       COUNT(*)                                             AS execucoes,
       SUM(e.status = 'SUCESSO')                            AS ok,
       ROUND(100.0 * SUM(e.status = 'SUCESSO') / COUNT(*), 1) AS pct_ok
  FROM execucoes e JOIN alvos a ON a.id = e.alvo_id
 WHERE e.iniciado_em >= datetime('now', '-30 days') AND e.status <> 'EM_ANDAMENTO'
 GROUP BY a.id;

-- 3) Backups que geraram arquivo mas NÃO restauraram (os mais perigosos)
SELECT a.nome, e.iniciado_em, e.erro
  FROM execucoes e JOIN alvos a ON a.id = e.alvo_id
 WHERE e.status = 'FALHA_RESTAURACAO'
 ORDER BY e.iniciado_em DESC;

-- 4) Tamanho dos backups bons ao longo do tempo (para ver crescimento ou queda brusca)
SELECT a.nome, e.iniciado_em, ROUND(e.tamanho_bytes / 1024.0, 1) AS kb
  FROM execucoes e JOIN alvos a ON a.id = e.alvo_id
 WHERE e.status = 'SUCESSO'
 ORDER BY a.nome, e.iniciado_em;

-- 5) Quanto tempo leva o backup e a restauração (média por banco)
SELECT a.nome,
       ROUND(AVG(e.duracao_backup_s), 1)       AS media_backup_s,
       ROUND(AVG(e.duracao_restauracao_s), 1)  AS media_restauracao_s
  FROM execucoes e JOIN alvos a ON a.id = e.alvo_id
 WHERE e.status = 'SUCESSO'
 GROUP BY a.id;

-- 6) Espaço em disco ocupado pelos backups que ainda existem
SELECT a.nome, COUNT(*) AS arquivos, ROUND(SUM(e.tamanho_bytes) / 1048576.0, 2) AS mb
  FROM execucoes e JOIN alvos a ON a.id = e.alvo_id
 WHERE e.arquivo IS NOT NULL AND e.apagado = 0
 GROUP BY a.id;

-- 7) Alertas das últimas 24 horas e se chegaram ao destino
SELECT criado_em, tipo, enviado, resultado
  FROM alertas
 WHERE criado_em >= datetime('now', '-1 day')
 ORDER BY criado_em DESC;

-- 8) Bancos sem nenhum backup restaurável (precisam de atenção)
SELECT a.nome
  FROM alvos a
 WHERE NOT EXISTS (SELECT 1 FROM execucoes e WHERE e.alvo_id = a.id AND e.status = 'SUCESSO');
