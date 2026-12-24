import { api } from "./api.js";
import { carimbo } from "./lista.js";
import { aviso, comEspera, confirmar } from "./ui.js";
import { ROTULO_STATUS, anexar, bytes, dataHora, duracao, h, haQuanto, intervaloLegivel, limpar, svg } from "./util.js";

let abertoId = null;
let expandida = null;
let temporizador = null;
let acoes = {};
let estadoAnterior = null;

export function gavetaAbertaId() { return abertoId; }

export function fecharGaveta() {
  const eraAberta = abertoId !== null;
  abertoId = null; expandida = null; estadoAnterior = null;
  clearTimeout(temporizador);
  document.getElementById("gaveta").hidden = true;
  document.getElementById("cortina").hidden = true;
  document.body.style.overflow = "";
  if (eraAberta) acoes.recarregar?.();   // a lista atrás da gaveta não pode ficar com dados velhos
}

export async function abrirGaveta(id, funcoes) {
  acoes = funcoes;
  abertoId = id; expandida = null; estadoAnterior = null;
  document.getElementById("cortina").hidden = false;
  document.getElementById("cortina").onclick = fecharGaveta;
  document.getElementById("gaveta").hidden = false;
  document.body.style.overflow = "hidden";
  await desenhar(true);
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && abertoId && !document.querySelector("dialog[open]")) fecharGaveta(); });

/** Atualiza a gaveta aberta (chamada também pelo ciclo de atualização do painel). */
export async function atualizarGaveta() { if (abertoId) await desenhar(false); }

async function desenhar(primeira) {
  clearTimeout(temporizador);
  const id = abertoId;
  const gaveta = document.getElementById("gaveta");
  let banco, execucoes, serie;
  try {
    [banco, execucoes, serie] = await Promise.all([api.banco(id), api.execucoes(id), api.serie(id)]);
  } catch (e) {
    if (id !== abertoId) return;
    if (e.status === 404) { fecharGaveta(); return; }
    if (primeira) { anexar(limpar(gaveta), h("p", { class: "erro" }, e.message)); }
    return;
  }
  if (id !== abertoId) return; // fechou ou trocou de banco no meio do caminho

  const ancora = gaveta.scrollTop;
  const emAndamento = banco.estado === "em_andamento";
  const acabouDeTerminar = estadoAnterior === "em_andamento" && !emAndamento;
  estadoAnterior = banco.estado;
  if (acabouDeTerminar) acoes.recarregar?.();
  const nova = [
    cabecalho(banco),
    botoes(banco),
    blocoGrafico(serie),
    blocoConfiguracao(banco),
    blocoHistorico(banco, execucoes),
  ];
  anexar(limpar(gaveta), nova);
  gaveta.scrollTop = ancora;
  if (primeira) gaveta.querySelector("h2")?.focus();
  temporizador = setTimeout(() => atualizarGaveta(), emAndamento ? 2500 : 15000);
  if (expandida) await mostrarDetalheDaExecucao(expandida, true);
}

function cabecalho(b) {
  return h("div", {},
    h("div", { class: "gaveta__topo" },
      h("h2", { tabindex: "-1" }, b.nome),
      h("button", { class: "botao botao--discreto botao--pequeno", type: "button", "aria-label": "Fechar detalhes", onclick: fecharGaveta }, "Fechar")),
    carimbo(b.estado),
    h("p", { class: `gaveta__sub${b.estado === "falha" ? " msg-erro" : ""}` }, b.motivo),
  );
}

function botoes(b) {
  const rodar = h("button", { class: "botao botao--primario", disabled: b.estado === "em_andamento" },
    b.estado === "em_andamento" ? "Rodando" : "Rodar agora");
  rodar.addEventListener("click", () => comEspera(rodar, async () => {
    try { await api.executar(b.id); aviso("Backup iniciado."); await acoes.recarregar(); await atualizarGaveta(); }
    catch (e) { aviso(e.message, true); }
  }));
  const pausar = h("button", { class: "botao" }, b.ativo ? "Pausar agendamento" : "Retomar agendamento");
  pausar.addEventListener("click", () => comEspera(pausar, async () => {
    try { await api.pausar(b.id, !b.ativo); await acoes.recarregar(); await atualizarGaveta(); }
    catch (e) { aviso(e.message, true); }
  }));
  const apagar = h("button", { class: "botao botao--perigo" }, "Remover");
  apagar.addEventListener("click", async () => {
    const sim = await confirmar({
      titulo: `Remover ${b.nome}?`,
      texto: "O histórico e todos os arquivos de backup deste banco serão apagados do disco. O banco original não é tocado.",
      rotulo: "Remover banco", perigo: true,
    });
    if (!sim) return;
    try { await api.apagar(b.id); fecharGaveta(); aviso(`${b.nome} removido.`); await acoes.recarregar(); }
    catch (e) { aviso(e.message, true); }
  });
  return h("div", { class: "gaveta__acoes" }, rodar,
    h("button", { class: "botao", type: "button", onclick: () => acoes.editar(b) }, "Editar"), pausar, apagar);
}

// --- gráfico de tamanho ---------------------------------------------------------------------------------
function blocoGrafico(serie) {
  const bloco = h("section", { class: "bloco" }, h("h3", {}, "Tamanho dos backups restaurados"));
  if (!serie.length) {
    bloco.append(h("p", { class: "dica" }, "O gráfico aparece depois do primeiro backup bem-sucedido."));
    return bloco;
  }
  if (serie.length === 1) {
    bloco.append(h("p", {}, `Primeiro backup restaurado: ${bytes(serie[0].tamanho_bytes)}.`),
      h("p", { class: "dica" }, "O gráfico aparece a partir do segundo backup, para mostrar se o tamanho cresce, cai ou se mantém."));
    return bloco;
  }
  const L = 640, A = 130, ME = 6, MD = 6, MT = 14, MB = 14;
  const valores = serie.map((p) => p.tamanho_bytes ?? 0);
  const maximo = Math.max(...valores), minimo = Math.min(...valores);
  const folga = (maximo - minimo) || Math.max(maximo, 1) * 0.2;
  const topo = maximo + folga * 0.15, base = Math.max(0, minimo - folga * 0.15);
  const x = (i) => (serie.length === 1 ? L / 2 : ME + (i * (L - ME - MD)) / (serie.length - 1));
  const y = (v) => MT + ((topo - v) * (A - MT - MB)) / ((topo - base) || 1);
  const pontos = valores.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const resumo = `Tamanho de ${serie.length} backups, de ${bytes(valores[0])} para ${bytes(valores.at(-1))}; maior ${bytes(maximo)}.`;
  const grafico = svg("svg", { class: "grafico", viewBox: `0 0 ${L} ${A}`, role: "img", "aria-label": resumo },
    svg("line", { x1: ME, x2: L - MD, y1: A - MB, y2: A - MB, stroke: "#c7ccd4", "stroke-width": 1 }),
    serie.length > 1 && svg("polyline", { points: pontos, fill: "none", stroke: "#1b2430", "stroke-width": 2, "stroke-linejoin": "round" }),
    ...valores.map((v, i) => svg("circle", { cx: x(i).toFixed(1), cy: y(v).toFixed(1), r: i === valores.length - 1 ? 4.5 : 2.5,
      fill: i === valores.length - 1 ? "#137a4e" : "#1b2430" })),
  );
  bloco.append(grafico, h("p", { class: "grafico__legenda" }, resumo));
  return bloco;
}

// --- configuração ---------------------------------------------------------------------------------------------
function blocoConfiguracao(b) {
  const linhas = [
    ["Servidor", `${b.host}:${b.porta}`], ["Banco", b.banco], ["Usuário", b.usuario],
    ["Usuário de restauração", b.usuario_restore ? `${b.usuario_restore} (senha própria: ${b.tem_senha_restore ? "sim" : "não, usa a do banco"})` : "o mesmo do banco"],
    ["Frequência", intervaloLegivel(b.intervalo_minutos)],
    ["Guardar", `${b.retencao_qtd} ${b.retencao_qtd === 1 ? "backup" : "backups"}`],
    ["Tolerância de linhas", `${String(b.tolerancia_linhas_pct).replace(".", ",")}%`],
    ["Alerta de tamanho", `variação acima de ${b.variacao_tamanho_pct}%`],
    ["Em disco agora", `${b.backups_em_disco} ${b.backups_em_disco === 1 ? "arquivo" : "arquivos"}, ${bytes(b.espaco_em_disco_bytes)}`],
  ];
  return h("section", { class: "bloco" }, h("h3", {}, "Configuração"),
    h("dl", { class: "dados" }, linhas.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])));
}

// --- histórico ----------------------------------------------------------------------------------------------------
function blocoHistorico(b, execucoes) {
  const bloco = h("section", { class: "bloco" }, h("h3", {}, "Histórico"));
  if (!execucoes.length) { bloco.append(h("p", { class: "dica" }, "Nenhuma execução ainda. Use “Rodar agora” para fazer a primeira.")); return bloco; }
  bloco.append(h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "Quando"), h("th", {}, "Resultado"), h("th", { class: "num" }, "Tamanho"), h("th", { class: "num" }, "Duração"))),
    h("tbody", {}, execucoes.flatMap((e) => {
      const abrir = () => { expandida = expandida === e.id ? null : e.id; desenhar(false); };
      const linha = h("tr", { class: "linha-clicavel", tabindex: "0", "aria-expanded": String(expandida === e.id), dataset: { exec: e.id },
        onclick: abrir, onkeydown: (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrir(); } } },
        h("td", {}, dataHora(e.iniciado_em), h("div", { class: "dica" }, e.origem === "AGENDADA" ? "agendado" : "manual")),
        h("td", {}, h("span", { class: `pilula pilula--${e.status}` }, ROTULO_STATUS[e.status] ?? e.status),
          e.erro && h("div", { class: "msg-erro" }, e.erro)),
        h("td", { class: "num" }, bytes(e.tamanho_bytes)),
        h("td", { class: "num" }, duracao((e.duracao_backup_s ?? 0) + (e.duracao_restauracao_s ?? 0) || null)));
      const extra = expandida === e.id
        ? h("tr", {}, h("td", { colspan: "4" }, h("div", { class: "detalhe-exec", id: `exec-${e.id}` }, "Carregando…"))) : null;
      return [linha, extra];
    }))));
  return bloco;
}

async function mostrarDetalheDaExecucao(id, silencioso) {
  const alvo = document.getElementById(`exec-${id}`);
  if (!alvo) return;
  try {
    const d = await api.execucao(id);
    const v = d.verificacao;
    anexar(limpar(alvo),
      h("h4", {}, "Prova de restauração"),
      v ? [
        h("p", {}, v.ok
          ? `${v.tabelas_verificadas} ${v.tabelas_verificadas === 1 ? "tabela restaurada" : "tabelas restauradas"}, ${v.linhas_verificadas.toLocaleString("pt-BR")} linhas conferidas.`
          : "A restauração não bateu com o banco original."),
        v.ausentes?.length ? h("div", {}, "Tabelas que não voltaram:", h("ul", { class: "simples" }, v.ausentes.map((t) => h("li", { class: "mono" }, t)))) : null,
        v.divergentes?.length ? h("div", {}, "Contagens diferentes:", h("ul", { class: "simples" }, v.divergentes.map((x) =>
          h("li", {}, h("span", { class: "mono" }, x.tabela), `: original ${x.linhas_origem_min === x.linhas_origem_max ? x.linhas_origem_min : `${x.linhas_origem_min} a ${x.linhas_origem_max}`}, restauradas ${x.linhas_restauradas}`)))) : null,
        v.avisos?.length ? h("div", {}, "Avisos:", h("ul", { class: "simples" }, v.avisos.map((a) => h("li", {}, a)))) : null,
      ] : h("p", { class: "dica" }, d.status === "EM_ANDAMENTO" ? `Em andamento: ${d.etapa}.` : "Esta execução não chegou à etapa de verificação."),
      h("dl", { class: "dados", style: "margin-top:.9rem" },
        h("dt", {}, "Arquivo"), h("dd", {}, d.arquivo ? [h("span", { class: "mono" }, d.arquivo), d.arquivo_existe ? "" : " (apagado pela retenção)"] : "–"),
        h("dt", {}, "Backup levou"), h("dd", {}, duracao(d.duracao_backup_s)),
        h("dt", {}, "Restauração levou"), h("dd", {}, duracao(d.duracao_restauracao_s)),
        h("dt", {}, "SHA-256"), h("dd", { class: "hash" }, d.sha256 ?? "–"),
        h("dt", {}, "Terminou"), h("dd", {}, d.finalizado_em ? `${dataHora(d.finalizado_em)} (${haQuanto(d.finalizado_em)})` : "–")),
    );
  } catch (e) { if (!silencioso) aviso(e.message, true); anexar(limpar(alvo), h("p", { class: "erro" }, e.message)); }
}
