import { api, quandoSessaoExpirar, sessao } from "./api.js";
import { abrirFormulario } from "./formulario.js";
import { abrirGaveta, atualizarGaveta } from "./gaveta.js";
import { desenharLista } from "./lista.js";
import { desenharAlertas, desenharSistema, ligarBotaoDeTeste } from "./telas.js";
import { comEspera } from "./ui.js";

const $ = (id) => document.getElementById(id);
let bancos = [];
let aba = "bancos";
let ciclo = null;

function mostrar(tela) {
  $("tela-login").hidden = tela !== "login";
  $("tela-painel").hidden = tela !== "painel";
}

// --- dados ------------------------------------------------------------------------------------------------
async function recarregar() {
  try {
    bancos = await api.bancos();
    desenharLista(bancos, { abrir, cadastrar, recarregar });
  } catch (e) {
    if (e.status !== 401) {
      $("lista-bancos").setAttribute("aria-busy", "false");
      if (!bancos.length) $("titulo-bancos").textContent = e.message;
    }
  }
}

const acoesDaGaveta = { recarregar, editar: (b) => abrirFormulario(b, async () => { await recarregar(); await atualizarGaveta(); }) };
function abrir(id) { abrirGaveta(id, acoesDaGaveta); }
function cadastrar() { abrirFormulario(null, async (novo) => { await recarregar(); abrir(novo.id); }); }

function agendarProximaAtualizacao() {
  clearTimeout(ciclo);
  const rodando = bancos.some((b) => b.estado === "em_andamento");
  ciclo = setTimeout(async () => {
    if (!document.hidden && aba === "bancos" && sessao.token()) await recarregar();
    agendarProximaAtualizacao();
  }, rodando ? 2500 : 15000);
}

// --- abas -------------------------------------------------------------------------------------------------
async function irParaAba(nome) {
  aba = nome;
  for (const b of document.querySelectorAll(".aba")) { if (b.dataset.aba === nome) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); }
  $("vista-bancos").hidden = nome !== "bancos";
  $("vista-alertas").hidden = nome !== "alertas";
  $("vista-sistema").hidden = nome !== "sistema";
  if (nome === "bancos") await recarregar();
  if (nome === "alertas") await desenharAlertas();
  if (nome === "sistema") await desenharSistema();
}

// --- login e sessão ------------------------------------------------------------------------------------------
function irParaLogin() {
  clearTimeout(ciclo);
  sessao.limpar();
  mostrar("login");
  $("form-login").elements.email.focus();
}

async function iniciarPainel() {
  mostrar("painel");
  await irParaAba("bancos");
  agendarProximaAtualizacao();
}

quandoSessaoExpirar(() => {
  irParaLogin();
  const erro = $("erro-login");
  erro.textContent = "Sua sessão acabou. Entre de novo.";
  erro.hidden = false;
});

$("form-login").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.currentTarget;
  const erro = $("erro-login");
  erro.hidden = true;
  if (!f.checkValidity()) { f.reportValidity(); return; }
  await comEspera(f.querySelector("[type=submit]"), async () => {
    try {
      const r = await api.entrar(f.elements.email.value.trim(), f.elements.senha.value);
      sessao.definir(r.token);
      f.reset();
      await iniciarPainel();
    } catch (e) { erro.textContent = e.message; erro.hidden = false; f.elements.senha.select(); }
  });
});

$("btn-sair").addEventListener("click", irParaLogin);
$("btn-novo").addEventListener("click", cadastrar);
document.querySelectorAll(".aba").forEach((b) => b.addEventListener("click", () => irParaAba(b.dataset.aba)));
document.addEventListener("visibilitychange", () => { if (!document.hidden && sessao.token() && aba === "bancos") recarregar(); });
ligarBotaoDeTeste();

// --- partida -------------------------------------------------------------------------------------------------------
(async function partir() {
  if (!sessao.token()) { irParaLogin(); return; }
  try { await api.eu(); await iniciarPainel(); } catch { irParaLogin(); }
})();
