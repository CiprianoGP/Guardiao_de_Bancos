// Funções de apoio. Todo texto vindo da API entra na tela por textContent (nunca innerHTML),
// porque mensagens de erro de banco podem conter qualquer coisa.

export function h(tag, attrs = {}, ...filhos) {
  const el = document.createElement(tag);
  for (const [chave, valor] of Object.entries(attrs || {})) {
    if (valor === false || valor == null) continue;
    if (chave === "class") el.className = valor;
    else if (chave === "dataset") Object.assign(el.dataset, valor);
    else if (chave.startsWith("on") && typeof valor === "function") el.addEventListener(chave.slice(2), valor);
    else if (valor === true) el.setAttribute(chave, "");
    else el.setAttribute(chave, valor);
  }
  return anexar(el, ...filhos);
}

/** Como el.append(), mas achata listas aninhadas e ignora null/false (o append nativo escreveria "false"). */
export function anexar(el, ...filhos) {
  for (const filho of filhos.flat(Infinity)) {
    if (filho == null || filho === false) continue;
    el.append(filho.nodeType ? filho : document.createTextNode(String(filho)));
  }
  return el;
}

export function svg(tag, attrs = {}, ...filhos) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  filhos.flat(Infinity).forEach((f) => f && el.append(f));
  return el;
}

export function limpar(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

export function bytes(n) {
  if (n == null) return "–";
  const unidades = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < unidades.length - 1) { v /= 1024; i++; }
  return `${v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(1).replace(".", ",")} ${unidades[i]}`;
}

export function duracao(segundos) {
  if (segundos == null) return "–";
  if (segundos < 1) return "<1 s";
  if (segundos < 60) return `${Math.round(segundos)} s`;
  const m = Math.floor(segundos / 60);
  const s = Math.round(segundos % 60);
  if (m < 60) return s ? `${m} min ${s} s` : `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

export function haQuanto(iso, agora = Date.now()) {
  if (!iso) return null;
  const s = Math.max(0, (agora - new Date(iso).getTime()) / 1000);
  if (s < 45) return "há menos de 1 min";
  const min = Math.round(s / 60);
  if (min < 60) return `há ${min} min`;
  const horas = Math.round(s / 3600);
  if (horas < 24) return `há ${horas} h`;
  const dias = Math.round(s / 86400);
  return dias === 1 ? "há 1 dia" : `há ${dias} dias`;
}

export function emQuanto(iso, agora = Date.now()) {
  if (!iso) return null;
  const s = (new Date(iso).getTime() - agora) / 1000;
  if (s <= 60) return "agora";
  const min = Math.round(s / 60);
  if (min < 60) return `em ${min} min`;
  const horas = Math.round(s / 3600);
  if (horas < 24) return `em ${horas} h`;
  return `em ${Math.round(s / 86400)} d`;
}

const fmtData = new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
export function dataHora(iso) {
  return iso ? fmtData.format(new Date(iso)).replace(",", "") : "–";
}

export function intervaloLegivel(min) {
  if (min % 1440 === 0) return min === 1440 ? "todo dia" : `a cada ${min / 1440} dias`;
  if (min % 60 === 0) return min === 60 ? "a cada hora" : `a cada ${min / 60} h`;
  return `a cada ${min} min`;
}

export const ROTULO_ESTADO = {
  ok: "Restaurável",
  falha: "Falhou",
  atrasado: "Atrasado",
  em_andamento: "Em andamento",
  sem_backup: "Sem backup",
  pausado: "Pausado",
};

export const ROTULO_STATUS = {
  SUCESSO: "Restaurado com sucesso",
  FALHA_BACKUP: "Falha no backup",
  FALHA_RESTAURACAO: "Backup não restaurou",
  EM_ANDAMENTO: "Em andamento",
};

export const ROTULO_ALERTA = {
  BACKUP_FALHOU: "Backup falhou",
  RESTAURACAO_FALHOU: "Restauração falhou",
  BACKUP_ATRASADO: "Backup atrasado",
  TAMANHO_ANORMAL: "Tamanho anormal",
  RECUPERADO: "Recuperado",
  TESTE: "Teste",
};
