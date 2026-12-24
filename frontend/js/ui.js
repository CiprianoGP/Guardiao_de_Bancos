import { h, limpar } from "./util.js";

export function aviso(texto, falha = false) {
  const caixa = document.getElementById("avisos");
  const el = h("div", { class: `toast${falha ? " toast--falha" : ""}` }, texto);
  caixa.append(el);
  setTimeout(() => el.remove(), falha ? 8000 : 4500);
}

/** Pergunta antes de uma ação sem volta. Devolve uma Promise<boolean>. */
export function confirmar({ titulo, texto, rotulo, perigo = false }) {
  const dialogo = document.getElementById("dialogo-confirmar");
  limpar(dialogo);
  return new Promise((resolver) => {
    const fechar = (valor) => { dialogo.close(); resolver(valor); };
    dialogo.addEventListener("cancel", () => resolver(false), { once: true });
    dialogo.append(
      h("form", { method: "dialog", onsubmit: (e) => { e.preventDefault(); fechar(true); } },
        h("h2", { id: "titulo-confirmar" }, titulo),
        h("p", {}, texto),
        h("div", { class: "rodape-dialogo" },
          h("button", { type: "button", class: "botao", onclick: () => fechar(false) }, "Cancelar"),
          h("button", { type: "submit", class: `botao ${perigo ? "botao--perigo" : "botao--primario"}` }, rotulo)),
      ),
    );
    dialogo.showModal();
  });
}

/** Desabilita o botão e mostra um indicador enquanto a promessa não termina. */
export async function comEspera(botao, promessaFn) {
  botao.disabled = true;
  botao.classList.add("ocupado");
  try { return await promessaFn(); }
  finally { botao.disabled = false; botao.classList.remove("ocupado"); }
}
