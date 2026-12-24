import { api } from "./api.js";
import { aviso, comEspera } from "./ui.js";
import { h, limpar } from "./util.js";

const FREQUENCIAS = [
  [15, "A cada 15 minutos"], [60, "A cada hora"], [360, "A cada 6 horas"], [720, "A cada 12 horas"],
  [1440, "Todo dia"], [10080, "Toda semana"],
];

function campo(rotulo, nome, { tipo = "text", valor = "", dica, obrigatorio = false, placeholder, autocomplete = "off", min, max, step } = {}) {
  return h("label", {}, rotulo,
    h("input", { name: nome, type: tipo, value: valor ?? "", required: obrigatorio, placeholder, autocomplete, min, max, step,
      spellcheck: "false", autocapitalize: "off" }),
    dica && h("span", { class: "dica" }, dica));
}

/** Abre o diálogo para cadastrar (banco = null) ou editar um banco. Chama aoSalvar() depois de salvar. */
export function abrirFormulario(banco, aoSalvar) {
  const editando = !!banco;
  const dialogo = document.getElementById("dialogo-banco");
  limpar(dialogo);

  const opcoes = [...FREQUENCIAS];
  if (editando && !opcoes.some(([m]) => m === banco.intervalo_minutos)) opcoes.push([banco.intervalo_minutos, `Personalizado (${banco.intervalo_minutos} min)`]);
  const atual = editando ? banco.intervalo_minutos : 1440;

  const erro = h("p", { class: "erro", role: "alert", hidden: true });
  const resultado = h("div", { class: "resultado-teste", role: "status", hidden: true });

  const form = h("form", { novalidate: true },
    h("h2", { id: "titulo-form" }, editando ? `Editar ${banco.nome}` : "Cadastrar banco"),
    campo("Nome", "nome", { valor: banco?.nome, obrigatorio: true, placeholder: "Loja, produção", dica: "Como este banco aparece no painel." }),
    h("div", { class: "grade3" },
      campo("Servidor", "host", { valor: banco?.host ?? "127.0.0.1", obrigatorio: true }),
      campo("Porta", "porta", { tipo: "number", valor: banco?.porta ?? 5432, obrigatorio: true, min: 1, max: 65535 })),
    campo("Banco de dados", "banco", { valor: banco?.banco, obrigatorio: true }),
    h("div", { class: "grade2" },
      campo("Usuário", "usuario", { valor: banco?.usuario, obrigatorio: true, autocomplete: "off", dica: "Só leitura basta. Veja o README." }),
      campo("Senha", "senha", { tipo: "password", obrigatorio: !editando, autocomplete: "new-password",
        placeholder: editando ? "Em branco mantém a atual" : "" })),
    h("fieldset", {},
      h("legend", {}, "Teste de restauração"),
      h("p", { class: "dica" }, "O Guardião restaura cada backup num banco temporário para provar que funciona. Para isso precisa de um usuário com permissão CREATEDB. Deixe em branco para usar o mesmo usuário do banco."),
      h("div", { class: "grade2" },
        campo("Usuário de restauração", "usuario_restore", { valor: banco?.usuario_restore ?? "" }),
        campo("Senha desse usuário", "senha_restore", { tipo: "password", autocomplete: "new-password",
          placeholder: editando && banco.tem_senha_restore ? "Em branco mantém a atual" : "" }))),
    h("fieldset", {},
      h("legend", {}, "Agenda"),
      h("div", { class: "grade2" },
        h("label", {}, "Frequência",
          h("select", { name: "intervalo_minutos" }, opcoes.map(([m, r]) => h("option", { value: m, selected: m === atual }, r)))),
        campo("Quantos backups guardar", "retencao_qtd", { tipo: "number", valor: banco?.retencao_qtd ?? 7, min: 1, max: 365, obrigatorio: true,
          dica: "Os mais antigos são apagados. O último restaurável nunca é." })),
      h("details", {},
        h("summary", {}, "Ajustes avançados"),
        h("div", { class: "grade2", style: "margin-top:.75rem" },
          campo("Tolerância de linhas (%)", "tolerancia_linhas_pct", { tipo: "number", valor: banco?.tolerancia_linhas_pct ?? 0, min: 0, max: 10, step: "0.1",
            dica: "Diferença aceita entre o banco e a restauração. 0 exige contagens iguais." }),
          campo("Alertar se o tamanho variar mais de (%)", "variacao_tamanho_pct", { tipo: "number", valor: banco?.variacao_tamanho_pct ?? 50, min: 5, max: 500 })))),
    erro, resultado,
    h("div", { class: "rodape-dialogo" },
      h("button", { type: "button", class: "botao esq", id: "btn-testar-conexao" }, "Testar conexão"),
      h("button", { type: "button", class: "botao", onclick: () => dialogo.close() }, "Cancelar"),
      h("button", { type: "submit", class: "botao botao--primario" }, editando ? "Salvar alterações" : "Cadastrar")),
  );

  const ler = () => {
    const f = new FormData(form);
    const texto = (k) => String(f.get(k) ?? "").trim();
    return {
      nome: texto("nome"), host: texto("host"), porta: Number(f.get("porta")), banco: texto("banco"), usuario: texto("usuario"),
      senha: String(f.get("senha") ?? "") || null,
      usuario_restore: texto("usuario_restore") || null, senha_restore: String(f.get("senha_restore") ?? "") || null,
      intervalo_minutos: Number(f.get("intervalo_minutos")), retencao_qtd: Number(f.get("retencao_qtd")),
      tolerancia_linhas_pct: Number(f.get("tolerancia_linhas_pct") || 0), variacao_tamanho_pct: Number(f.get("variacao_tamanho_pct") || 50),
      ativo: editando ? banco.ativo : true,
    };
  };
  const mostrarErro = (msg) => { erro.textContent = msg; erro.hidden = !msg; };

  form.querySelector("#btn-testar-conexao").addEventListener("click", (ev) => comEspera(ev.currentTarget, async () => {
    mostrarErro(""); resultado.hidden = true;
    const dados = ler();
    if (!editando && !dados.senha) { mostrarErro("Informe a senha para testar."); return; }
    try {
      const r = await api.testar(dados, banco?.id);
      resultado.className = "resultado-teste ok"; resultado.textContent = `Conectou. PostgreSQL ${r.versao}. As permissões de leitura e de restauração estão corretas.`;
    } catch (e) { resultado.className = "resultado-teste falha"; resultado.textContent = e.message; }
    resultado.hidden = false;
  }));

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    mostrarErro("");
    if (!form.checkValidity()) { form.reportValidity(); return; }
    const botao = form.querySelector("[type=submit]");
    await comEspera(botao, async () => {
      try {
        const dados = ler();
        const salvo = editando ? await api.salvar(banco.id, dados) : await api.criar(dados);
        dialogo.close();
        aviso(editando ? "Alterações salvas." : `${salvo.nome} cadastrado. Rode o primeiro backup para ver a prova de restauração.`);
        await aoSalvar(salvo);
      } catch (e) { mostrarErro(e.message); }
    });
  });

  dialogo.append(form);
  dialogo.showModal();
  form.querySelector("input")?.focus();
}
