import { api } from "./api.js";
import { comEspera } from "./ui.js";
import { ROTULO_ALERTA, anexar, bytes, dataHora, h, haQuanto, limpar } from "./util.js";

export async function desenharAlertas() {
  const area = document.getElementById("lista-alertas");
  let lista;
  try { lista = await api.alertas(); } catch (e) { anexar(limpar(area), h("p", { class: "erro" }, e.message)); return; }
  limpar(area);
  if (!lista.length) {
    area.append(h("div", { class: "vazio" }, h("h2", {}, "Nenhum alerta até agora"),
      h("p", {}, "Quando um backup falhar, a restauração não bater ou um backup atrasar, o aviso aparece aqui e vai para o Telegram ou e-mail configurados.")));
    return;
  }
  area.append(...lista.map((a) => h("article", { class: "alerta" },
    h("div", { class: "alerta__quando" }, dataHora(a.criado_em), h("div", {}, haQuanto(a.criado_em))),
    h("div", {},
      h("span", { class: `pilula ${a.tipo === "RECUPERADO" ? "pilula--ok" : a.tipo === "TESTE" ? "" : "pilula--falha"}` }, ROTULO_ALERTA[a.tipo] ?? a.tipo),
      a.banco && h("strong", { style: "margin-left:.6rem" }, a.banco),
      h("p", { class: "alerta__msg" }, a.mensagem),
      h("p", { class: "alerta__res" }, a.enviado ? `Enviado: ${a.resultado}` : `Não enviado: ${a.resultado}`)))));
}

export function ligarBotaoDeTeste() {
  const botao = document.getElementById("btn-alerta-teste");
  const msg = document.getElementById("msg-alerta-teste");
  botao.addEventListener("click", () => comEspera(botao, async () => {
    msg.hidden = false;
    try {
      const r = await api.alertaTeste();
      msg.className = `aviso ${r.enviado ? "ok-aviso" : "erro-aviso"}`;
      msg.textContent = r.enviado ? `Alerta de teste enviado. ${r.resultado}` : `Não foi enviado. ${r.resultado}`;
      await desenharAlertas();
    } catch (e) { msg.className = "aviso erro-aviso"; msg.textContent = e.message; }
  }));
}

export async function desenharSistema() {
  const area = document.getElementById("conteudo-sistema");
  let s;
  try { s = await api.sistema(); } catch (e) { anexar(limpar(area), h("p", { class: "erro" }, e.message)); return; }
  const faltando = Object.values(s.ferramentas).some((f) => !f.caminho);
  const usado = s.disco_total_bytes - s.disco_livre_bytes;
  anexar(limpar(area),
    faltando && h("p", { class: "aviso erro-aviso" },
      "Faltam ferramentas do PostgreSQL. Instale o PostgreSQL e adicione a pasta bin ao PATH, ou defina GUARDIAO_PG_BIN no arquivo .env."),
    h("div", { class: "sistema-grade" },
      h("section", {}, h("h3", { class: "sub" }, "Ferramentas do PostgreSQL"),
        h("table", {}, h("tbody", {}, Object.entries(s.ferramentas).map(([nome, f]) => h("tr", {},
          h("td", { class: "mono" }, nome),
          h("td", {}, f.caminho
            ? [h("span", { class: "pilula pilula--ok" }, f.versao ?? "encontrado"), h("div", { class: "hash" }, f.caminho)]
            : h("span", { class: "pilula pilula--falha" }, "não encontrado"))))))),
      h("section", {}, h("h3", { class: "sub" }, "Alertas"),
        s.canais_de_alerta.length
          ? h("p", {}, "Canais ativos: ", h("strong", {}, s.canais_de_alerta.join(", ")), ".")
          : h("p", {}, "Nenhum canal configurado. Os alertas ficam só neste painel. Configure Telegram ou e-mail no arquivo .env (modelo em .env.exemplo).")),
      h("section", {}, h("h3", { class: "sub" }, "Execução"),
        h("dl", { class: "dados" },
          h("dt", {}, "Agendador"), h("dd", {}, s.agendador_ativo ? "ligado" : "desligado (só backups manuais)"),
          h("dt", {}, "Pasta dos backups"), h("dd", { class: "hash" }, s.pasta_de_backups),
          h("dt", {}, "Disco"), h("dd", {}, `${bytes(s.disco_livre_bytes)} livres de ${bytes(s.disco_total_bytes)} (${Math.round((usado * 100) / s.disco_total_bytes)}% em uso)`),
          h("dt", {}, "Versão"), h("dd", {}, s.versao)))));
}
