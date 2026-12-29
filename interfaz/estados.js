// Pestañas de estado con su número de ofertas.
export default function ({ data, parentElement, setTriggerValue }) {
  const nav = parentElement.querySelector("nav");
  data.grupos.forEach(({ id, nombre, total }, i) => {
    const boton = nav.children[i] ?? nav.appendChild(document.createElement("button"));
    boton.type = "button";
    const cuenta = document.createElement("span");
    cuenta.textContent = total;
    boton.replaceChildren(nombre, cuenta);
    if (id === data.actual) boton.setAttribute("aria-current", "page");
    else boton.removeAttribute("aria-current");
    boton.onclick = () => setTriggerValue("elegido", id);
  });
}
