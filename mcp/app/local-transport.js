// A fresh TLS connection verifies the app certificate from the private discovery file before
// sending HTTP headers or a body. Node's HTTPS client never follows redirects.
import { request } from "node:https";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

export function localFetch(url, init, certificate) {
  const message = new Request(url, { ...init, redirect: "error" });
  return new Promise((resolve, reject) => {
    const outgoing = request(url, {
      method: message.method, headers: Object.fromEntries(message.headers), ca: certificate,
      rejectUnauthorized: true, agent: false, minVersion: "TLSv1.2", signal: init.signal,
    }, (incoming) => {
      const status = incoming.statusCode;
      const noBody = [204, 205, 304].includes(status) || message.method === "HEAD";
      if (noBody) incoming.resume();
      resolve(new Response(noBody ? null : Readable.toWeb(incoming), { status, headers: incoming.headers }));
    });
    outgoing.on("error", reject);
    if (message.body) pipeline(Readable.fromWeb(message.body), outgoing).catch(reject);
    else outgoing.end();
  });
}
