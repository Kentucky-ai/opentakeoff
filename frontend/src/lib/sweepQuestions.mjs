// One review question per physical spot, shared by manual and agent sweeps.
// Keep the strongest reading and disclose how many alternatives were grouped.
export function clusterSweepQuestions(rows, rect) {
  const radius=Math.max(6,Math.hypot(rect[1][0]-rect[0][0],rect[1][1]-rect[0][1])/4);
  const out=[];
  for(const row of [...rows].sort((a,b)=>b.score-a.score)) {
    const twin=out.find(other=>Math.hypot(other.at[0]-row.at[0],other.at[1]-row.at[1])<=radius);
    if(twin)twin.readings+=(row.readings||1);
    else out.push({...row,readings:row.readings||1});
  }
  return out;
}
