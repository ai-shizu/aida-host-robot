import { dimensions } from './model.js';

const ink = '#314657', blue = '#317cff', muted = '#738493';
const line = (x1,y1,x2,y2,extra='') => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" ${extra}/>`;
const txt = (x,y,t,extra='') => `<text x="${x}" y="${y}" ${extra}>${t}</text>`;
function dim(x1,y1,x2,y2,label,vertical=false){
  return `<g stroke="${blue}" stroke-width="1" fill="none">${line(x1,y1,x2,y2,'marker-start="url(#arr)" marker-end="url(#arr)"')}${vertical ? line(x1-6,y1,x1+12,y1)+line(x2-6,y2,x2+12,y2) : line(x1,y1-7,x1,y1+10)+line(x2,y2-7,x2,y2+10)}</g>${txt(vertical?x1-10:(x1+x2)/2,vertical?(y1+y2)/2:y1-8,label,`fill="${blue}" text-anchor="${vertical?'end':'middle'}" font-size="12"`)}`;
}
function leader(x,y,ex,ey,label){return `<g fill="none" stroke="${muted}" stroke-width="1">${line(x,y,ex,ey)}<circle cx="${x}" cy="${y}" r="2" fill="${blue}"/></g>${txt(ex+5,ey+4,label,'font-size="11"')}`;}
export function mechanicalDrawing(diameter=140){
  const d=dimensions(diameter), k=1.5, r=d.radius*k, top=245-r, bottom=245+r;
  const front=(cx,side=false)=>`<g>
    <circle cx="${cx}" cy="245" r="${r}" fill="#eff4f7" stroke="${ink}" stroke-width="1.6"/>
    <circle cx="${cx}" cy="245" r="${r-3.75}" fill="none" stroke="#c0cdd7"/>
    ${line(cx-r-15,245,cx+r+15,245,'stroke="#a8b9c8" stroke-dasharray="8 4 2 4"')}
    ${line(cx,top-60,cx,bottom+15,'stroke="#a8b9c8" stroke-dasharray="8 4 2 4"')}
    <path d="M${cx-45},${top-4.5} a45,45 0 0 1 90,0 Z" fill="#e8ded0" stroke="${ink}"/>
    ${side?`<rect x="${cx+22}" y="${top-39}" width="8" height="26" rx="4" fill="#263744"/>`:`<rect x="${cx-25}" y="${top-38}" width="50" height="25" rx="12" fill="#263744"/><circle cx="${cx-9}" cy="${top-26}" r="3" fill="#b5c2cf"/><circle cx="${cx+9}" cy="${top-26}" r="3" fill="#b5c2cf"/>`}
    <path d="M${cx-36},${245-41*k*d.scale} H${cx+36} V${245+23*k*d.scale} H${cx-36} Z" fill="none" stroke="#9aabb8" stroke-dasharray="4 3"/>
    <rect x="${cx-51*d.scale}" y="${245+23*k*d.scale}" width="${102*d.scale}" height="6" rx="2" fill="#bdcbd6" stroke="${ink}"/>
    <rect x="${cx-27*d.scale}" y="${245+33*k*d.scale}" width="${54*d.scale}" height="19" rx="3" fill="#8fa995" stroke="${ink}"/>
    <rect x="${cx-31*d.scale}" y="${245+49*k*d.scale}" width="${62*d.scale}" height="16" rx="5" fill="#a7adb5" stroke="${ink}"/>
    <path d="M${cx-30},${245+23*k*d.scale} L${cx-24},${top+15} H${cx+24} L${cx+30},${245+23*k*d.scale}" fill="none" stroke="#a7b5bf" stroke-width="4"/>
    <rect x="${cx-27}" y="${top+6}" width="15" height="7" fill="#d6a269" stroke="${ink}"/><rect x="${cx+12}" y="${top+6}" width="15" height="7" fill="#d6a269" stroke="${ink}"/>
    ${[-1,1].map(s=>`<g transform="translate(${cx+s*d.wheelOffset*k},${245-d.wheelY*k})"><circle r="${d.wheelRadius*k}" fill="#668893" stroke="${ink}"/><circle r="${(d.wheelRadius-3*d.scale)*k}" fill="none" stroke="#bfd1d5" stroke-dasharray="3 3"/><circle r="${3*d.scale}" fill="#c2b386" stroke="${ink}"/></g>`).join('')}
    ${txt(cx,417,side?'B — 側面断面（概念）':'A — 正面断面（概念）','font-size="14" text-anchor="middle" font-weight="600"')}
  </g>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 800" role="img" aria-label="AIDA 正面・側面・平面寸法図。すべてミリメートル。仮寸法は未確定。">
    <defs><marker id="arr" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M10 0 L0 5 L10 10" fill="none" stroke="${blue}" stroke-width="1.3"/></marker></defs>
    <rect x="0" y="0" width="1120" height="800" fill="white"/>
    <g font-family="system-ui, sans-serif" fill="${ink}">
    ${txt(36,40,'AIDA / MECHANICAL STUDY','font-size="18" font-weight="700" letter-spacing="2"')}
    ${txt(1084,40,'01 / 機構配置図','font-size="12" text-anchor="end"')}
    ${line(36,60,1084,60,`stroke="#dce3e8"`)}
    ${front(235)}${front(675,true)}
    ${dim(235-r,390,235+r,390,`φ${diameter}（検討値）`)}
    ${dim(86,top-49.5,86,bottom,`H ${d.totalHeight}` ,true)}
    ${dim(190,top-64,280,top-64,`φ${d.headDiameter} 仮`)}
    ${leader(260,top+10,355,top-12,'03 磁石 / 支持ブリッジ')}
    ${leader(235+75*d.scale,245+40*d.scale,355,270,'04 オムニ輪 ×4')}
    ${leader(245,245+80*d.scale,355,337,'06 キール（仮）')}
    ${leader(691,top-27,827,110,'02 丸液晶・カメラ')}
    ${leader(675+r-2,227,827,185,'01 球殻 t2.5 仮')}
    ${leader(675,245+56*d.scale,827,285,'05 電池・本体ESP32')}
    <path d="M${675+65*d.scale},${245+55*d.scale} L${675+135*d.scale},${bottom+24}" fill="none" stroke="#bd814e" stroke-width="1.5" stroke-dasharray="5 4"/>
    ${leader(675+83*d.scale,245+72*d.scale,865,335,'07 ToF光路・要検証')}
    ${line(36,430,1084,430,'stroke="#dce3e8"')}
    <g transform="translate(238,580)">
    <circle r="${r}" fill="#f3f7f9" stroke="${ink}" stroke-width="1.6"/>
    <circle r="45" fill="none" stroke="#c3b498" stroke-dasharray="5 4"/>
    ${line(-r-15,0,r+15,0,'stroke="#a8b9c8" stroke-dasharray="8 4 2 4"')}${line(0,-r-15,0,r+15,'stroke="#a8b9c8" stroke-dasharray="8 4 2 4"')}
    <rect x="-36" y="-36" width="72" height="72" rx="8" fill="#d9e3eb" stroke="${ink}"/>
    ${[0,90,180,270].map(a=>`<g transform="rotate(${a})"><rect x="${67*d.scale}" y="-16" width="20" height="32" rx="6" fill="#668893" stroke="${ink}"/><rect x="${38*d.scale}" y="-8" width="${29*d.scale}" height="16" rx="2" fill="#c2b386" stroke="${ink}"/></g>`).join('')}
    <circle r="6" fill="#8fa995"/>${txt(0,r+30,'C — 平面 / 直交2対','font-size="14" text-anchor="middle" font-weight="600"')}
    </g>
    ${txt(467,478,'寸法・読み方','font-size="16" font-weight="600"')}
    ${txt(467,510,`球殻外径  ${diameter} mm（原案範囲：120–150 mm）`,'font-size="13"')}
    ${txt(467,538,`全高  ${d.totalHeight} mm / 頭部 φ${d.headDiameter} × H${d.headHeight} / 隙間${d.gap} mm`,'font-size="13"')}
    ${txt(467,566,'球殻厚 2.5 mm / 車輪 φ24 mm（球径140 mm時）','font-size="13"')}
    ${txt(467,594,'車輪・シャーシは球径に追従する概念表示。既製部品は採寸が必要。','font-size="12" fill="#738493"')}
    ${txt(467,626,'実線：概念外形   破線：隠れ線・検討光路   一点鎖線：中心線','font-size="12" fill="#738493"')}
    ${txt(467,658,'原案：build_pdf.py:93,101–105,179–183','font-size="12" fill="#738493"')}
    ${txt(467,684,'磁気支持・ローラー・内部配置は追加検討案。予圧・配線・公差は省略。','font-size="12" fill="#738493"')}
    <rect x="36" y="725" width="1048" height="48" fill="#f5f7f9" stroke="#dce3e8"/>
    ${txt(51,747,'NOT FOR FABRICATION / 製作用図面ではありません','font-size="12" font-weight="600"')}
    ${txt(51,764,'単位 mm | 寸法を優先・表示縮尺不同 | 未記載の寸法・重量・公差・保持力・検知性能は未確定','font-size="11" fill="#738493"')}
    </g></svg>`;
}

export function architectureDrawing(){
  const box=(x,y,w,h,label,sub,kind='')=>`<g><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="8" fill="${kind==='safe'?'#eef5ef':kind==='server'?'#eef3fc':'#f8fafc'}" stroke="${kind==='safe'?'#86a88a':'#cbd7e1'}"/><text x="${x+16}" y="${y+28}" font-size="15" font-weight="600">${label}</text><text x="${x+16}" y="${y+51}" font-size="11" fill="#738493">${sub}</text></g>`;
  const arrow=(points,label,x,y)=>`<polyline points="${points}" fill="none" stroke="#879cae" stroke-width="1.5" marker-end="url(#flow)"/>${label?`<text x="${x}" y="${y}" font-size="11" fill="#738493">${label}</text>`:''}`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 710" role="img" aria-label="AIDAシステム構成図。本体停止系は通信とサーバーから独立する設計案。"><defs><marker id="flow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0 L10 5 L0 10" fill="none" stroke="#879cae"/></marker></defs><rect width="1080" height="710" fill="white"/><g font-family="system-ui,sans-serif" fill="#314657">
  ${txt(32,38,'AIDA / SYSTEM ARCHITECTURE','font-size="18" font-weight="700" letter-spacing="1.5"')}${txt(32,62,'構成検討案：通信方式・ピン配置・電源定格は未確定','font-size="12" fill="#738493"')}
  <rect x="22" y="90" width="1036" height="184" rx="12" fill="none" stroke="#cbd7e1" stroke-dasharray="5 4"/>${txt(38,113,'SERVER / 場を読む','font-size="11" fill="#738493"')}
  ${box(40,132,224,96,'音声・カメラ入力','ASR / 視覚入力・キーワード','server')}${box(333,132,286,96,'LLM facilitator + Jev','共通点・話題供給 / 介入・退避判断','server')}${box(688,132,330,96,'表現・モーション指示','静かなTTS / nod・deny・joy・prompt・retreat','server')}
  ${arrow('264,176 328,176','入力',280,165)}${arrow('619,176 683,176','決定',635,165)}
  <rect x="22" y="317" width="492" height="340" rx="12" fill="none" stroke="#cbd7e1"/>${txt(38,341,'HEAD / 表情・視線','font-size="11" fill="#738493"')}
  ${box(40,365,212,78,'ESP32-S3 丸液晶','1.28インチ / 顔表示')}${box(280,365,212,78,'XIAO ESP32S3 Sense','カメラ専用')}
  ${box(40,491,452,78,'音響・頭部電源（要軽量化）','マイク / 小声の再生 / 電源。スピーカー本体移設も比較')}
  ${arrow('385,365 385,299 145,299 145,233','カメラ無線 / 要帯域設計',154,291)}
  ${arrow('770,228 770,293 145,293 145,360','表情・音声 / 無線方式未確定',509,285)}
  <rect x="540" y="317" width="518" height="340" rx="12" fill="none" stroke="#86a88a"/>${txt(556,341,'BODY / 独立した安全停止','font-size="11" fill="#668b6e"')}
  ${box(558,365,220,78,'ToF + 6軸IMU','縁・姿勢・すべり / 欠測も監視','safe')}${box(812,365,226,78,'ESP32 本体制御','ローカル判定 / 通信タイムアウト','safe')}
  ${box(558,491,220,78,'電池・保護・電源分配','電源断 / 充電方式は要設計')}${box(812,491,226,78,'モータードライバー','N20 ×4 → クロス型オムニ駆動','safe')}
  ${arrow('778,404 807,404','',0,0)}${arrow('925,443 925,486','停止 / 速度指令',938,471)}${arrow('853,228 1038,228 1038,357','上位指令',970,309)}${arrow('778,530 807,530','電力',779,553)}
  ${txt(558,606,'縁検知・通信断 → 本体側で減速 / 停止','font-size="14" font-weight="600" fill="#557c5d"')}${txt(558,630,'サーバー応答を待たない。制動性能・検知配置は要実測。','font-size="11" fill="#738493"')}
  ${txt(32,690,'原案：make_diagram2.py / build_pdf.py。安全監視と接続の整理図であり、回路図・確定プロトコルではありません。','font-size="11" fill="#738493"')}
  </g></svg>`;
}
