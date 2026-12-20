// Which product and tenant this server is (backend/product.py). Read once, before sign-in,
// so the sign-in page is branded with the customer company too. A failed read falls back
// to the plain product name — never another brand.
import { createContext, useContext, useEffect, useState } from "react";
import { api } from "./api.js";
import { setSuites } from "./lib/suites.js";
import { tx } from "./i18n/index.js";

const FALLBACK = { product: "opentakeoff", name: "OpenTakeoff", assistant: "Assistant", tenant: "", login: "email", terms_url: "/terms" };
const ProductCtx = createContext(FALLBACK);
// the assistant's name: the product's own word, said in the person's language while it is the default "Assistant" (the
// Library's top bar read "Assistant" in German: retest I4); a tenant's own name for it stays as it is
export const useProduct = () => {
  const p = useContext(ProductCtx);
  return p.assistant === FALLBACK.assistant ? { ...p, assistant: tx("Assistant") } : p;
};

export function ProductProvider({ children }) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    api.product().then((p) => { setSuites(p.suites); setInfo({ ...FALLBACK, ...p }); }).catch(() => setInfo(FALLBACK));
  }, []);
  useEffect(() => {
    if (info) document.title = info.tenant ? tx("{{tenant}} · OpenTakeoff", { tenant: info.tenant }) : "OpenTakeoff";
  }, [info]);
  if (!info) return null;   // one tiny public request; never flash the wrong brand
  return <ProductCtx.Provider value={info}>{children}</ProductCtx.Provider>;
}
