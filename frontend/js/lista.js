import { api } from "./api.js";
import { aviso, comEspera } from "./ui.js";
import { ROTULO_ESTADO, emQuanto, h, haQuanto, intervaloLegivel, limpar } from "./util.js";

const TOTAL_MARCAS = 14;

function manchete(bancos) {
  const total = bancos.length;
  if (!total) return [h("span", {}, "Nenhum banco protegido ainda.")];
  const ok = bancos.filter((b) => b.estado === "ok").length;
  const atencao = bancos.filter((b) => b.estado === "falha" || b.estado === "atrasado").length;
  if (atencao) {
    return [h("span", { class: "falha" }, String(atencao)),
      ` ${atencao === 1 ? "banco precisa" : "bancos precisam"} de atenção.`];
  }
  if (ok === total) {
    return [total === 1 ? "O banco tem " : `Os ${total} bancos têm `, h("span", { class: "ok" }, "backup restaurável"), "."];
  }
  return [h("span", { class: "ok" }, String(ok)), ` de ${total} ${total === 1 ? "banco tem" : "bancos têm"} backup restaurável.`];
}

export function marcasDeExecucao(historico) {
  const vazias = Math.max(0, TOTAL_MARCAS - historico.length);
  const rotulo = historico.length
    ? `Últimas ${historico.length} execuções: ${historico.filter((x) => x.status === "SUCESSO").length} com sucesso`
    : "Nenhuma execução ainda";
  return h("div", { class: "marcas", role: "img", "aria-label": rotulo },
    Array.from({ length: vazias }, () => h("span", { class: "marca-exec marca-exec--vazia" })),
    historico.map((x) => h("span", { class: `marca-exec marca-exec--${x.status}`, title: x.status })),
  );
}

export function carimbo(estado) {
  return h("span", { class: `carimbo carimbo--${estado}` }, ROTULO_ESTADO[estado] ?? estado);
}

function linhaDeProva(b) {
  const principal = b.ultimo_restauravel_em
    ? `Último backup restaurável ${haQuanto(b.ultimo_restauravel_em)}`
    : "Nenhum backup restaurável ainda";
  let apoio;
  // na lista só a parte legível; o texto técnico completo fica nos detalhes
  if (b.estado === "falha") apoio = h("small", { class: "msg-erro" }, b.motivo.split(" Detalhe técnico:")[0]);
  else if (b.estado === "em_andamento") apoio = h("small", {}, b.motivo);
  else if (b.estado === "pausado") apoio = h("small", {}, "Agendamento pausado.");
  else {
    const prox = emQuanto(b.proxima_execucao_em);
    apoio = h("small", {}, `Backup ${intervaloLegivel(b.intervalo_minutos)}${prox ? `, próximo ${prox}` : ""}.`);
  }
  return h("div", { class: "ficha__prova" }, principal, apoio, marcasDeExecucao(b.historico));
}

function ficha(b, abrir, recarregar) {
  const rodando = b.estado === "em_andamento";
  const botaoRodar = h("button", { class: "botao botao--pequeno", disabled: rodando }, rodando ? "Rodando" : "Rodar agora");
  botaoRodar.addEventListener("click", () => comEspera(botaoRodar, async () => {
    try { await api.executar(b.id); aviso(`Backup de ${b.nome} iniciado.`); await recarregar(); }
    catch (e) { aviso(e.message, true); }
  }));
  return h("article", { class: "ficha" },
    carimbo(b.estado),
    h("div", {},
      h("h2", { class: "ficha__nome" }, h("button", { type: "button", onclick: () => abrir(b.id) }, b.nome)),
      h("div", { class: "ficha__meta" }, `${b.usuario}@${b.host}:${b.porta}/${b.banco}`),
    ),
    linhaDeProva(b),
    h("div", { class: "ficha__acoes" },
      botaoRodar,
      h("button", { class: "botao botao--pequeno", type: "button", onclick: () => abrir(b.id) }, "Detalhes")),
  );
}

export function desenharLista(bancos, { abrir, cadastrar, recarregar }) {
  const titulo = document.getElementById("titulo-bancos");
  limpar(titulo).append(...manchete(bancos));
  const area = document.getElementById("lista-bancos");
  area.setAttribute("aria-busy", "false");
  limpar(area);
  if (!bancos.length) {
    area.append(h("div", { class: "vazio" },
      h("h2", {}, "Cadastre o primeiro banco"),
      h("p", {}, "O Guardião faz o backup, restaura numa cópia temporária e confere se as linhas voltaram. Só então marca como restaurável."),
      h("button", { class: "botao botao--primario", type: "button", onclick: cadastrar }, "Cadastrar banco")));
    return;
  }
  area.append(...bancos.map((b) => ficha(b, abrir, recarregar)));
}
