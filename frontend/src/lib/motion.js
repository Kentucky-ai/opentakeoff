// "smooth" scrolling unless the person asked their system for reduced motion (CSS `scroll-behavior` does not reach an explicit
// scrollIntoView({ behavior: "smooth" }) call).
export const scrollBehavior = () => (typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");
