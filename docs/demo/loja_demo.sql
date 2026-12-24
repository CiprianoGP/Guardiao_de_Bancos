-- Banco de demonstração do Guardião de Bancos: uma loja FICTÍCIA, com dados gerados.
-- Nada aqui é real. Rode com um superusuário (ex.: postgres):
--
--     psql -U postgres -h localhost -f docs/demo/loja_demo.sql
--
-- ATENÇÃO: as senhas abaixo são só para esta demonstração e são públicas (estão no GitHub).
-- Nunca use essas senhas, nem esse padrão de papéis com senha fraca, num servidor de verdade.

\set ON_ERROR_STOP on

DROP DATABASE IF EXISTS loja_demo WITH (FORCE);
CREATE DATABASE loja_demo;

-- Os dois papéis recomendados no README:
--   guardiao_leitura : só lê (pg_read_all_data). Usado para gerar o backup.
--   guardiao_restore : pode criar bancos (CREATEDB). Usado só para o teste de restauração.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'guardiao_leitura') THEN
    CREATE ROLE guardiao_leitura LOGIN PASSWORD 'demo-leitura-nao-use' IN ROLE pg_read_all_data;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'guardiao_restore') THEN
    CREATE ROLE guardiao_restore LOGIN CREATEDB PASSWORD 'demo-restore-nao-use';
  END IF;
END $$;

GRANT CONNECT ON DATABASE loja_demo TO guardiao_leitura;

\connect loja_demo

SELECT setseed(0.42);   -- mesmos dados sempre

CREATE TABLE clientes (
  id          serial PRIMARY KEY,
  nome        text NOT NULL,
  cidade      text NOT NULL,
  criado_em   date NOT NULL
);

CREATE TABLE produtos (
  id          serial PRIMARY KEY,
  nome        text NOT NULL,
  preco       numeric(10,2) NOT NULL CHECK (preco > 0)
);

CREATE TABLE pedidos (
  id          serial PRIMARY KEY,
  cliente_id  int NOT NULL REFERENCES clientes(id),
  feito_em    timestamp NOT NULL,
  status      text NOT NULL CHECK (status IN ('novo', 'pago', 'enviado', 'cancelado'))
);

CREATE TABLE itens_pedido (
  pedido_id   int NOT NULL REFERENCES pedidos(id),
  produto_id  int NOT NULL REFERENCES produtos(id),
  quantidade  int NOT NULL CHECK (quantidade > 0),
  PRIMARY KEY (pedido_id, produto_id)
);

CREATE INDEX ON pedidos (cliente_id);

INSERT INTO clientes (nome, cidade, criado_em)
SELECT 'Cliente ' || g,
       (ARRAY['Brasília', 'Taguatinga', 'Ceilândia', 'Goiânia', 'Anápolis', 'Planaltina'])[1 + g % 6],
       DATE '2025-01-01' + (g % 300)
FROM generate_series(1, 400) g;

INSERT INTO produtos (nome, preco)
SELECT 'Produto ' || g, round((5 + (g * 7919) % 480)::numeric + 0.90, 2)
FROM generate_series(1, 60) g;

INSERT INTO pedidos (cliente_id, feito_em, status)
SELECT 1 + (g * 31) % 400,
       TIMESTAMP '2026-01-01 08:00' + (g * interval '97 minutes'),
       (ARRAY['novo', 'pago', 'pago', 'enviado', 'enviado', 'cancelado'])[1 + g % 6]
FROM generate_series(1, 1500) g;

INSERT INTO itens_pedido (pedido_id, produto_id, quantidade)
SELECT p.id, 1 + (p.id * k) % 60, 1 + (p.id + k) % 4
FROM pedidos p, generate_series(1, 3) k
ON CONFLICT DO NOTHING;

GRANT USAGE ON SCHEMA public TO guardiao_leitura;

\echo
\echo 'Pronto: banco loja_demo criado.'
SELECT 'clientes' AS tabela, count(*) AS linhas FROM clientes
UNION ALL SELECT 'produtos', count(*) FROM produtos
UNION ALL SELECT 'pedidos', count(*) FROM pedidos
UNION ALL SELECT 'itens_pedido', count(*) FROM itens_pedido;
