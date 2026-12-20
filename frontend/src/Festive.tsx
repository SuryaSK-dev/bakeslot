import { useState } from "react";
import { Snowflake, X } from "lucide-react";
import { example } from "./example";

export function Festive() {
  const [scenario, select] = useState<keyof typeof example>("Booked");
  const rows = example[scenario];
  return <section className="festive" aria-label="Christmas Eve example">
    <div>
      <span className="season"><Snowflake size={18}/> Christmas Eve · Read-only example</span>
      <h2>Two cakes. One 6 pm slot.</h2>
      <p>The chocolate cake takes the rider’s 5:30 pm trip. Vanilla gets the next available delivery at 6:30 pm. What if something breaks?</p>
      <div className="scenarios">
        {(Object.keys(example) as (keyof typeof example)[]).map(key =>
          <button key={key} aria-pressed={key === scenario} onClick={() => select(key)}>{key}</button>)}
      </div>
    </div>
    <div className="ticket" aria-live="polite">
      <table>
        <caption>24 Dec · Step start times in IST</caption>
        <thead><tr><th>Stage</th><th>Chocolate</th><th>Vanilla</th></tr></thead>
        <tbody>{["Prep", "Bake", "Decorate", "Ride", "Delivery"].map((stage, i) =>
          <tr key={stage}><th scope="row">{stage}</th>{rows.map((row, j) =>
            <td key={j}>{row[i] === example.Booked[j][i] ? row[i] : <mark>{row[i]}</mark>}</td>)}</tr>)}</tbody>
      </table>
      <p>{scenario === "Booked" ? "Both cakes cool for at least an hour without tying up the oven."
        : scenario.startsWith("Oven") ? "Start chocolate prep 90 minutes earlier to keep both deliveries on time."
        : "Vanilla keeps its ride. Offer 7 pm for chocolate and check with the customer before approval."}</p>
    </div>
  </section>;
}

export function InstallHint() {
  const [hidden, hide] = useState(() => {
    try { return !!sessionStorage.getItem("install-dismissed"); } catch { return false; }
  });
  if (hidden) return null;
  return <div className="install">
    <span>For quick access, choose <strong>Add to Home Screen</strong> in Share or your browser menu.</span>
    <button aria-label="Dismiss installation tip" onClick={() => {
      hide(true);
      try { sessionStorage.setItem("install-dismissed", "1"); } catch { /* Private browsing */ }
    }}><X size={18}/></button>
  </div>;
}
