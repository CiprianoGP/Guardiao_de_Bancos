// Cliente da API. O token fica só em sessionStorage (some ao fechar a aba) e, se a API disser
// 401, o painel volta para o login.
const CHAVE = "guardiao.token";

function guardar() {
  try { return sessionStorage; } catch { return null; }
}
let tokenEmMemoria = null;

export const sessao = {
  token() { return tokenEmMemoria ?? guardar()?.getItem(CHAVE) ?? null; },
  definir(t) { tokenEmMemoria = t; try { guardar()?.setItem(CHAVE, t); } catch { /* sem storage: só em memória */ } },
  limpar() { tokenEmMemoria = null; try { guardar()?.removeItem(CHAVE); } catch { /* idem */ } },
};

export class ErroApi extends Error {
  constructor(status, mensagem) { super(mensagem); this.status = status; }
}

let aoExpirar = () => {};
export function quandoSessaoExpirar(fn) { aoExpirar = fn; }

async function chamar(metodo, caminho, corpo) {
  const cabecalhos = { Accept: "application/json" };
  if (corpo !== undefined) cabecalhos["Content-Type"] = "application/json";
  const token = sessao.token();
  if (token) cabecalhos.Authorization = `Bearer ${token}`;
  let r;
  try {
    r = await fetch(`/api${caminho}`, { method: metodo, headers: cabecalhos, body: corpo === undefined ? undefined : JSON.stringify(corpo) });
  } catch {
    throw new ErroApi(0, "Não consegui falar com o Guardião. Confira se o servidor está rodando.");
  }
  if (r.status === 204) return null;
  let dados = null;
  try { dados = await r.json(); } catch { /* sem corpo JSON */ }
  if (!r.ok) {
    if (r.status === 401 && caminho !== "/auth/entrar") { sessao.limpar(); aoExpirar(); }
    const detalhe = dados && dados.detail;
    throw new ErroApi(r.status, typeof detalhe === "string" ? detalhe : `Erro ${r.status}.`);
  }
  return dados;
}

export const api = {
  entrar: (email, senha) => chamar("POST", "/auth/entrar", { email, senha }),
  eu: () => chamar("GET", "/auth/eu"),
  bancos: () => chamar("GET", "/alvos"),
  banco: (id) => chamar("GET", `/alvos/${id}`),
  criar: (dados) => chamar("POST", "/alvos", dados),
  salvar: (id, dados) => chamar("PUT", `/alvos/${id}`, dados),
  testar: (dados, id) => chamar("POST", `/alvos/testar${id ? `?alvo_id=${id}` : ""}`, dados),
  pausar: (id, ativo) => chamar("POST", `/alvos/${id}/ativo`, { ativo }),
  apagar: (id) => chamar("DELETE", `/alvos/${id}`),
  executar: (id) => chamar("POST", `/alvos/${id}/executar`),
  execucoes: (id) => chamar("GET", `/alvos/${id}/execucoes?limite=40`),
  serie: (id) => chamar("GET", `/alvos/${id}/serie`),
  execucao: (id) => chamar("GET", `/execucoes/${id}`),
  sistema: () => chamar("GET", "/sistema"),
  alertas: () => chamar("GET", "/alertas"),
  alertaTeste: () => chamar("POST", "/alertas/teste"),
};
