// Lista de ofertas: una pulsación abre la oferta; con el foco dentro, también las flechas.
// Los textos vienen de los portales: se escriben siempre con textContent, nunca como HTML.
const nodo = (etiqueta, clase, texto) => {
  const n = document.createElement(etiqueta);
  if (clase) n.className = clase;
  if (texto) n.textContent = texto;
  return n;
};

export default function ({ data, parentElement, setTriggerValue }) {
  const lista = parentElement.querySelector("ul");
  const botones = () => [...lista.querySelectorAll("button")];

  const senalar = (id) => {
    for (const b of botones()) {
      const actual = b.dataset.id === String(id);
      b.setAttribute("aria-current", actual);
      b.tabIndex = actual ? 0 : -1; // un solo alto con el tabulador
    }
  };
  const elegir = (id) => {
    senalar(id);
    clearTimeout(lista.espera); // al dejar pulsada una flecha solo se abre la última
    lista.espera = setTimeout(() => setTriggerValue("elegida", Number(id)), 120);
  };

  const filas = JSON.stringify(data.filas);
  if (lista.filas !== filas) {
    const conFoco = parentElement.activeElement?.dataset?.id;
    lista.replaceChildren(...data.filas.map((f) => {
      const boton = nodo("button");
      boton.type = "button";
      boton.dataset.id = f.id;
      const datos = nodo("span", "datos");
      datos.append(nodo("span", "", f.empresa), nodo("span", "", f.lugar));
      boton.append(nodo("span", "titulo", f.titulo), nodo("span", "fecha", f.fecha),
                   datos, nodo("span", "marca", f.marca));
      const li = nodo("li");
      li.append(boton);
      return li;
    }));
    lista.filas = filas;
    if (conFoco) {
      (lista.querySelector(`[data-id="${conFoco}"]`)
        ?? lista.querySelector(`[data-id="${data.elegida}"]`))?.focus({ preventScroll: true });
    }
  }
  senalar(data.elegida);
  if (lista.elegida !== data.elegida) {
    lista.elegida = data.elegida;
    lista.querySelector('[aria-current="true"]')?.scrollIntoView({ block: "nearest" });
    document.querySelector(".st-key-cuerpo")?.scrollTo(0, 0); // la oferta se lee desde arriba
  }

  lista.onclick = (e) => {
    const boton = e.target.closest("button");
    if (boton) elegir(boton.dataset.id);
  };
  lista.onkeydown = (e) => {
    const todos = botones();
    const i = todos.indexOf(e.target.closest("button"));
    const destino = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: todos.length - 1 }[e.key];
    if (destino === undefined) return;
    e.preventDefault();
    e.stopPropagation();
    if (todos[destino]) {
      todos[destino].focus();
      elegir(todos[destino].dataset.id);
    }
  };
}
