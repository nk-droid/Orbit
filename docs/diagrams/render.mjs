import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import ELK from 'elkjs/lib/elk.bundled.js'

const here = dirname(fileURLToPath(import.meta.url))
const output = resolve(here, '../assets/diagrams')
const catalog = JSON.parse(await readFile(resolve(here, 'catalog.json'), 'utf8'))
const check = process.argv.includes('--check')
const elk = new ELK()
const C = { canvas: '#060b14', panel: '#0d1725', line: '#24384b', ink: '#e7f1fa', muted: '#9fb3c8',
  cyan: '#67deed', purple: '#b0a0ff', green: '#7ce2b2', amber: '#f4c181', red: '#ed9caa' }
const FONT = "'IBM Plex Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif"
const xml = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const num = n => Math.round(n * 10) / 10
const clean = s => String(s ?? '').replaceAll('<br/>', '\n').replaceAll('<br>', '\n').replaceAll('<br />', '\n').replaceAll('\u2192', ' to ')
function measure(s, size) {
  return [...s].reduce((sum, ch) => sum + (/[ilI.,:;!'|]/.test(ch) ? .25 : /[MW@%]/.test(ch) ? .85 : /[A-Z0-9]/.test(ch) ? .61 : /\s/.test(ch) ? .3 : .52), 0) * size
}
function wrap(s, width, size = 20) {
  return clean(s).split('\n').flatMap(paragraph => {
    const lines = []; let line = ''
    for (const word of paragraph.split(/\s+/).filter(Boolean)) {
      if (measure((line ? line + ' ' : '') + word, size) <= width) { line += (line ? ' ' : '') + word; continue }
      if (line) lines.push(line)
      line = ''
      for (const ch of word) {
        if (measure(line + ch, size) > width && line) { lines.push(line); line = '' }
        line += ch
      }
    }
    if (line) lines.push(line)
    return lines.length ? lines : ['']
  })
}
function text(x, y, value, { size = 20, color = C.ink, weight = 400, width, line = size * 1.35, anchor = 'start', spacing } = {}) {
  const lines = Array.isArray(value) ? value : width ? wrap(value, width, size) : clean(value).split('\n')
  return '<text x="' + num(x) + '" y="' + num(y) + '" fill="' + color + '" font-family="' + xml(FONT) + '" font-size="' + size + '" font-weight="' + weight + '" text-anchor="' + anchor + '"' + (spacing ? ' letter-spacing="' + spacing + '"' : '') + '>' +
    lines.map((part, i) => '<tspan x="' + num(x) + '" dy="' + (i ? num(line) : 0) + '">' + xml(part) + '</tspan>').join('') + '</text>'
}
const rect = (x,y,w,h,fill=C.panel,stroke=C.line,r=18,extra='') => '<rect x="'+num(x)+'" y="'+num(y)+'" width="'+num(w)+'" height="'+num(h)+'" rx="'+r+'" fill="'+fill+'" stroke="'+stroke+'" '+extra+'/>'
const circle = (x,y,r,fill,stroke='none') => '<circle cx="'+num(x)+'" cy="'+num(y)+'" r="'+r+'" fill="'+fill+'" stroke="'+stroke+'"/>'
function icon(name, x, y, color=C.cyan, scale=1) {
  const shapes = {
    orbit: '<circle cx="12" cy="12" r="5"/><ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(-35 12 12)"/><circle cx="20" cy="6" r="2" fill="currentColor"/>',
    cloud: '<path d="M7 18h11a4 4 0 0 0 .6-8A7 7 0 0 0 5.1 9 4.5 4.5 0 0 0 7 18Z"/>',
    device: '<rect x="3" y="3" width="14" height="12" rx="2"/><path d="M6 19h8M10 15v4"/><rect x="17" y="9" width="5" height="12" rx="1.5"/>',
    shield: '<path d="m12 2 8 4v6c0 5-8 10-8 10S4 17 4 12V6Z"/><path d="m8 12 3 3 5-6"/>',
    data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
    code: '<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-3-16-2 20"/>',
    check: '<rect x="3" y="3" width="18" height="18" rx="5"/><path d="m7 12 4 4 6-8"/>',
    branch: '<path d="M5 3v12c0 4 5 5 7 5M5 8c0 4 13 1 13 7"/><circle cx="5" cy="3" r="2"/><circle cx="18" cy="17" r="2"/><circle cx="14" cy="20" r="2"/>',
    user: '<circle cx="12" cy="7" r="4"/><path d="M4 22v-3a8 8 0 0 1 16 0v3"/>',
    layers: '<path d="m12 2 11 6-11 6L1 8Zm-9 11 9 5 9-5M3 18l9 5 9-5"/>',
  }
  return '<g transform="translate('+num(x)+' '+num(y)+') scale('+scale+')" color="'+color+'" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+(shapes[name] || shapes.layers)+'</g>'
}
function tone(value) {
  const s = String(value).toLowerCase()
  if (/failure|failed|reject|invalid|unauthorized|forbidden|unknown|unavailable|error|cancel|expired|stale/.test(s)) return 'red'
  if (/decision|approval|consent|choose|review|permission|confirm|ready local|valid occurrence|verified\?/.test(s)) return 'amber'
  if (/firebase ai|gemini|model|live |inference|foundation|nan[o]|llm|tts/.test(s)) return 'purple'
  if (/sqlite|cache|outbox|memory|store|receipt|database|encrypt|private|succeed|complete|validated|on this device/.test(s)) return 'green'
  return 'cyan'
}
function typeIcon(value) {
  const s = String(value).toLowerCase()
  if (/firebase auth|approval|consent|permission|verify|review|guard|validate|policy/.test(s)) return 'shield'
  if (/sqlite|cache|outbox|memory|database|encrypt|store/.test(s)) return 'data'
  if (/firebase|gemini|cloud|model|nano|live/.test(s)) return 'cloud'
  if (/client|android|macos|device|ios|web|screen|chrome/.test(s)) return 'device'
  if (/user|you/.test(s)) return 'user'
  if (/check|succeed|complete|evidence/.test(s)) return 'check'
  return 'layers'
}
function route(points, { color = C.cyan, dashed = false, bidirectional = false, width = 2 } = {}) {
  if (points.length < 2) return ''
  let d = 'M' + points[0].map(num).join(' ')
  for (let i = 1; i < points.length - 1; i++) {
    const prev=points[i-1], p=points[i], next=points[i+1]
    const a=Math.hypot(p[0]-prev[0],p[1]-prev[1]), b=Math.hypot(next[0]-p[0],next[1]-p[1])
    const r=Math.min(10,a/2,b/2)
    if (!a || !b) continue
    const enter=[p[0]-(p[0]-prev[0])*r/a,p[1]-(p[1]-prev[1])*r/a]
    const leave=[p[0]+(next[0]-p[0])*r/b,p[1]+(next[1]-p[1])*r/b]
    d+=' L'+enter.map(num).join(' ')+' Q'+p.map(num).join(' ')+' '+leave.map(num).join(' ')
  }
  d+=' L'+points.at(-1).map(num).join(' ')
  return '<path d="'+d+'" fill="none" stroke="'+color+'" stroke-width="'+width+'" stroke-opacity=".74" stroke-linecap="round" stroke-linejoin="round"'+(dashed?' stroke-dasharray="6 6"':'')+' marker-end="url(#arrow)"'+(bidirectional?' marker-start="url(#arrow-start)"':'')+'/>'
}
function pill(x,y,label,color=C.cyan,{size=13,pad=12}={}) {
  const w=measure(label,size)*1.12+label.length*.5+pad*2
  return rect(x,y,w,28,C.panel,color,14,'stroke-opacity=".45"')+text(x+pad,y+19,label,{size,color,weight:600,spacing:.4})
}
function frame(diagram,w,h,body,{subtitle=diagram.subtitle,footer=diagram.footer}={}) {
  const titleSize = w < 1100 ? 31 : 36
  const titleLines=wrap(diagram.title,w-154,titleSize)
  const top=70+titleLines.length*44
  return '<svg xmlns="http://www.w3.org/2000/svg" width="'+num(w)+'" height="'+num(h)+'" viewBox="0 0 '+num(w)+' '+num(h)+'" role="img" aria-labelledby="title description">\n'+
    '<title id="title">'+xml(diagram.title)+'</title><desc id="description">'+xml(diagram.description || diagram.subtitle)+'</desc>\n'+
    '<defs><radialGradient id="glow" cx="15%" cy="0%" r="80%"><stop offset="0" stop-color="#123140" stop-opacity=".55"/><stop offset=".68" stop-color="#060b14" stop-opacity="0"/></radialGradient>'+
    '<linearGradient id="card" x2="1" y2="1"><stop stop-color="#111f30"/><stop offset="1" stop-color="#0b1522"/></linearGradient>'+
    '<marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path d="m1 1 6 3-6 3" fill="none" stroke="#8ac3d2" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>'+
    '<marker id="arrow-start" markerWidth="8" markerHeight="8" refX="1" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="m7 1-6 3 6 3" fill="none" stroke="#8ac3d2" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>\n'+
    rect(1,1,w-2,h-2,C.canvas,C.line,24)+rect(2,2,w-4,h-4,'url(#glow)','none',24)+
    icon('orbit',w-85,36,C.cyan,1.55)+text(48,48,'ORBIT  /  '+diagram.category.toUpperCase(),{size:12,color:C.cyan,weight:600,spacing:2})+
    text(48,92,titleLines,{size:titleSize,weight:600,line:44})+
    text(48,top+8,subtitle,{size:18,color:C.muted,width:w-125,line:26})+
    '<path d="M48 '+(top+57)+'H'+(w-48)+'" stroke="'+C.line+'"/>\n'+body+'\n'+
    '<path d="M48 '+(h-58)+'H'+(w-48)+'" stroke="'+C.line+'"/>'+
    text(48,h-29,footer || 'Orbit · '+diagram.category,{size:13,color:C.muted,width:w-100,line:18})+'</svg>\n'
}
function card({x,y,w,h,title,body='',eyebrow='',color='cyan',glyph,number}) {
  const colorValue=C[color] || color
  let s=rect(x,y,w,h,'url(#card)',C.line,18)
  s+='<path d="M'+(x+1)+' '+(y+27)+'v'+Math.max(18,h-54)+'" stroke="'+colorValue+'" stroke-width="3" stroke-linecap="round"/>'
  const hasIcon=!!glyph
  if (hasIcon) s+=circle(x+35,y+36,19,C.canvas)+icon(glyph,x+23,y+24,colorValue)
  let ty=y+35
  if (eyebrow) { s+=text(x+(hasIcon?64:24),ty,eyebrow.toUpperCase(),{size:12,color:colorValue,weight:600,spacing:1.1}); ty+=hasIcon?40:30 }
  else if (hasIcon) ty=y+75
  const titleLines=wrap(title,w-48,number?25:23)
  s+=text(x+24,ty,titleLines,{size:number?25:23,weight:600,line:29})
  if(body) {
    const lines=wrap(body,w-48,19), baseline=ty+titleLines.length*29+13
    if(baseline+(lines.length-1)*26+5>y+h-10)throw new Error('Card text exceeds its bounds: '+title)
    s+=text(x+24,baseline,lines,{size:19,color:C.muted,line:26})
  }
  return s
}

async function graph(diagram) {
  const nodes=diagram.nodes.map(node=>{
    const parts=clean(node.label).split('\n')
    let title=parts.shift(), detail=parts.join(' · ')
    if(title.length>68 && title.includes(':')) { const cut=title.indexOf(':'); detail=title.slice(cut+1).trim()+(detail?' · '+detail:''); title=title.slice(0,cut) }
    const width=node.point?44:290
    const titles=wrap(title,width-48,22), details=detail?wrap(detail,width-48,18):[]
    const h=node.point?44:Math.max(100,30+titles.length*28+(details.length?14+details.length*24:0)+(node.group?25:0)+21)
    return { ...node,title,detail,titles,details,width,height:h,tone:node.tone || tone(node.label) }
  })
  const edgeMap=new Map()
  const reached=new Set(diagram.edges.length?[diagram.edges[0].from]:[])
  const edges=diagram.edges.map((edge,index)=>{
    const lines=edge.label?wrap(edge.label,184,16):[]
    const value={ ...edge,id:'e'+index,lines,labels:lines.length?[{text:edge.label,width:Math.max(...lines.map(l=>measure(l,16)))+18,height:lines.length*22+10,layoutOptions:{'elk.edgeLabels.inline':'false'}}]:[] }
    edgeMap.set(value.id,value)
    const primary=reached.has(edge.from)&&!reached.has(edge.to)
    if(reached.has(edge.from))reached.add(edge.to)
    return { id:value.id,sources:[value.from],targets:[value.to],labels:value.labels,layoutOptions:{'elk.layered.priority.direction':primary?'1000':'0'} }
  })
  const layout=await elk.layout({id:'root',layoutOptions:{
    'elk.algorithm':'layered','elk.direction':'DOWN','elk.edgeRouting':'ORTHOGONAL',
    'elk.spacing.nodeNode':'40','elk.layered.spacing.nodeNodeBetweenLayers':'78',
    'elk.spacing.edgeEdge':'22','elk.spacing.edgeNode':'28','elk.padding':'[top=24,left=24,bottom=24,right=24]',
    'elk.layered.layering.strategy':'COFFMAN_GRAHAM','elk.layered.layering.coffmanGraham.layerBound':'3',
    'elk.layered.nodePlacement.strategy':'NETWORK_SIMPLEX','elk.layered.mergeEdges':'false',
    'elk.layered.cycleBreaking.strategy':nodes.some(n=>n.point==='start')?'DFS_NODE_ORDER':'GREEDY',
    'elk.layered.spacing.edgeNodeBetweenLayers':'24','elk.randomSeed':'42'
  },children:nodes.map(n=>({id:n.id,width:n.width,height:n.height,layoutOptions:n.id==='start'?{'elk.layered.layering.layerConstraint':'FIRST'}:n.id==='end'?{'elk.layered.layering.layerConstraint':'LAST'}:{}})),edges})
  const w=Math.max(1120,layout.width+112), offsetX=(w-layout.width)/2, offsetY=202
  const notes=(diagram.notes || []).flatMap(n=>wrap(n,w-152,17))
  const h=offsetY+layout.height+Math.max(100,notes.length*25+96)
  let body='<g transform="translate('+num(offsetX)+' '+offsetY+')">'
  for(const e of layout.edges || []) {
    const edge=edgeMap.get(e.id)
    for(const sec of e.sections || []) {
      const points=[sec.startPoint,...(sec.bendPoints||[]),sec.endPoint].map(p=>[p.x,p.y])
      body+=route(points,{dashed:edge.dashed,bidirectional:edge.bidirectional,color:C[edge.color || 'cyan']})
    }
  }
  for(const placed of layout.children) {
    const n=nodes.find(n=>n.id===placed.id), x=placed.x,y=placed.y, color=C[n.tone]
    if(n.point) {
      body+=circle(x+22,y+22,15,C.canvas,color)+circle(x+22,y+22,n.point==='end'?8:5,color)
      continue
    }
    body+=rect(x,y,n.width,n.height,'url(#card)',C.line,16)
    body+='<path d="M'+(x+1)+' '+(y+23)+'v'+(n.height-46)+'" stroke="'+color+'" stroke-width="3" stroke-linecap="round"/>'
    let ty=y+34
    if(n.group) {body+=text(x+24,y+25,n.group.toUpperCase(),{size:11,color,weight:600,width:n.width-48,line:14,spacing:.65}); ty+=25}
    body+=text(x+24,ty,n.titles,{size:22,weight:600,line:28})
    if(n.details.length)body+=text(x+24,ty+n.titles.length*28+12,n.details,{size:18,color:C.muted,line:24})
    if(n.decision) body+='<path d="m'+(x+n.width-21)+' '+(y+11)+' 6 6-6 6-6-6Z" fill="'+C.amber+'" opacity=".8"/>'
  }
  for(const e of layout.edges || []) {
    const edge=edgeMap.get(e.id)
    for(const label of e.labels || []) {
      body+=rect(label.x-3,label.y-1,label.width+6,label.height+2,C.canvas,'none',7)
      body+=text(label.x+label.width/2,label.y+20,edge.lines,{size:16,color:C.muted,anchor:'middle',line:22})
    }
  }
  body+='</g>'
  if(notes.length)body+=text(64,offsetY+layout.height+40,notes,{size:17,color:C.muted,line:25})
  return {svg:frame(diagram,w,h,body),width:w,height:h,nodes:nodes.length}
}

function sequence(diagram) {
  const w=1200, left=126, cardWidth=1018
  let y=210, body='', step=0
  for(const [index,event] of diagram.events.entries()) {
    const note=event.kind==='note'
    const context=event.context?.join(' / ')
    const contextLines=context?wrap(context,cardWidth-52,14):[]
    const lines=wrap(event.text,cardWidth-54,note?18:22)
    const headerLines=wrap(note?'NOTE':diagram.actors[event.from]+'  →  '+diagram.actors[event.to],cardWidth-54,16)
    const h=note?lines.length*26+40:32+headerLines.length*22+(contextLines.length?contextLines.length*20+8:0)+lines.length*30+24
    const color=note?C.amber:event.delivery==='lost'?C.red:C[tone(diagram.actors[event.from])]
    if(index<diagram.events.length-1)body+='<path d="M76 '+(y+30)+'V'+(y+h+26)+'" stroke="'+C.line+'" stroke-width="2"/>'
    if(note) body+=circle(76,y+25,5,C.amber)
    else {step++;body+=circle(76,y+25,18,C.panel,color)+text(76,y+31,String(step).padStart(2,'0'),{size:12,color,weight:600,anchor:'middle'})}
    body+=rect(left,y,cardWidth,h,note?'#151c25':'url(#card)',note?'#66543b':C.line,16)
    let ty=y+28
    if(!note) {
      const from=diagram.actors[event.from],to=diagram.actors[event.to]
      if(headerLines.length===1) {
        const arrowX=left+26+measure(from,16)*1.1+16
        body+=text(left+26,ty,from,{size:16,color,weight:600})
        body+=route([[arrowX,ty-5],[arrowX+24,ty-5]],{color,width:1.4})
        body+=text(arrowX+38,ty,to,{size:16,color,weight:600})
      } else body+=text(left+26,ty,headerLines,{size:16,color,weight:600,line:22})
    }
    ty+=headerLines.length*22+8
    if(contextLines.length){body+=text(left+26,ty,contextLines,{size:14,color:C.amber,line:20});ty+=contextLines.length*20+8}
    body+=text(left+26,note?y+29:ty,lines,{size:note?18:22,color:note?C.amber:C.ink,line:note?26:30})
    y+=h+22
  }
  const h=y+66
  return {svg:frame(diagram,w,h,body),width:w,height:h,events:diagram.events.length}
}
function steps(diagram) {
  const w=1328,h=1032, gap=44, boxW=580, boxH=220, x=[62,686], y=[218,476,734]
  let body=''
  const slots=[[0,0],[1,0],[1,1],[0,1],[0,2],[1,2]]
  slots.forEach(([col,row],i)=>{
    if(i<slots.length-1) {
      const [nc,nr]=slots[i+1]
      body+=nr===row?route([[x[col]+(nc>col?boxW:0),y[row]+boxH/2],[x[nc]+(nc>col?0:boxW),y[nr]+boxH/2]]):
        route([[x[col]+boxW/2,y[row]+boxH],[x[nc]+boxW/2,y[nr]]])
    }
  })
  slots.forEach(([col,row],i)=>{
    const item=diagram.steps[i]
    body+=card({x:x[col],y:y[row],w:boxW,h:boxH,title:String(i+1).padStart(2,'0')+'  '+item.title,body:item.body,eyebrow:item.role,color:item.color,glyph:item.icon,number:true})
  })
  return {svg:frame(diagram,w,h,body),width:w,height:h}
}
function architecture(diagram) {
  const w=1400,h=1034
  let b=''
  b+=route([[358,338],[432,338],[432,288],[522,288]],{bidirectional:true})
  b+=route([[358,370],[454,370],[454,474],[522,474]])
  b+=route([[358,408],[400,408],[400,704],[522,704]],{bidirectional:true})
  b+=route([[872,680],[944,680],[944,532],[1014,532]])
  b+=route([[872,724],[944,724],[944,742],[1014,742]])
  b+=card({x:62,y:252,w:296,h:182,title:'Your Orbit clients',body:'Web · Android\nmacOS · iPhone / iPad',eyebrow:'One workspace',color:'cyan',glyph:'device'})
  b+=card({x:522,y:220,w:350,h:168,title:'Firebase AI Logic',body:'Gemini Live + App Check\nVoice, text and tool events',eyebrow:'Conversation',color:'purple',glyph:'cloud'})
  b+=card({x:522,y:414,w:350,h:126,title:'Firebase Authentication',body:'Verified account identity',eyebrow:'Identity',color:'green'})
  b+=card({x:522,y:622,w:350,h:164,title:'FastAPI',body:'Account data, commands\nand reviewed service actions',eyebrow:'Shared backend',color:'cyan',glyph:'layers'})
  b+=card({x:1014,y:444,w:324,h:178,title:'Private SQLite',body:'Reminders · tasks · workflows\nEncrypted memory and tokens',eyebrow:'Persistence',color:'green',glyph:'data'})
  b+=card({x:1014,y:658,w:324,h:242,title:'Connected services',body:'Google Workspace\nNotion · GitHub · Maps\nIsolated Playwright browser',eyebrow:'Approved operations',color:'amber',glyph:'shield'})
  b+=pill(67,474,'SHARED ACCOUNT',C.cyan)
  b+=text(68,540,'Start on one device.\nReview on another.',{size:26,weight:600,line:36})
  b+=text(68,634,'Live connects directly to Firebase.\nFastAPI coordinates your data\nand approved actions.',{size:19,color:C.muted,line:28})
  b+=pill(523,570,'LOCAL TASKS RUN ON THE CLIENT',C.green)
  return {svg:frame(diagram,w,h,b),width:w,height:h}
}
function inference(diagram) {
  const w=1400,h=1160, xs=[56,494,932], pw=412
  let b=''
  const panels=[
    {label:'01  CONVERSATION',color:'purple',intro:'Voice, typed turns and tools',cards:[
      {title:'Gemini Live',body:'Cloud conversation through\nFirebase AI Logic + App Check',glyph:'cloud',y:322,h:176},
      {title:'Speech + captions',body:'Audio, transcription and\nfunction-call events',glyph:'layers',y:572,h:164},
    ]},
    {label:'02  SHORT TASKS',color:'cyan',intro:'Memory, summaries, drafts and titles',cards:[
      {title:'Check the local route',body:'Model readiness + input budget\nPer-device cloud setting',glyph:'branch',y:322,h:176},
      {title:'On this device',body:'Gemini Nano or native\nApple Foundation Models',color:'green',y:548,h:128},
      {title:'Cloud when permitted',body:'Firebase AI Logic task model\nLocal readiness or size needs it;\ntask and device permission apply.',color:'purple',y:716,h:152},
    ]},
    {label:'03  SCREEN AWARENESS',color:'green',intro:'Web, Android and macOS',cards:[
      {title:'Your approval',body:'Review screen access and\nchoose the OS source',glyph:'shield',y:322,h:176},
      {title:'Local models only',body:'Nano · FastVLM · Mac OCR\n+ Apple Foundation Models',glyph:'device',y:572,h:164},
    ]},
  ]
  panels.forEach((p,i)=>{
    const x=xs[i]
    b+=rect(x,214,pw,854,'#09121f',C.line,20)
    b+=text(x+24,253,p.label,{size:15,color:C[p.color],weight:600,spacing:1})
    b+=text(x+24,285,p.intro,{size:17,color:C.muted,width:pw-48,line:24})
    for(let j=0;j<p.cards.length-1;j++){
      const a=p.cards[j],n=p.cards[j+1]
      b+=route([[x+pw/2,a.y+a.h],[x+pw/2,n.y]],{color:C[p.color],dashed:i===1&&j===1})
    }
    if(i===1) {
      b+=route([[x+16,430],[x+7,430],[x+7,792],[x+16,792]],{color:C.purple})
      b+=text(x+pw/2+14,532,'Ready + within budget',{size:12,color:C.muted})
      b+=text(x+pw/2+14,700,'Permitted fallback',{size:12,color:C.muted})
    }
    p.cards.forEach(c=>{b+=card({...c,x:x+16,w:pw-32,color:c.color||p.color})})
    if(i===0) b+=text(x+26,819,'LIVE USES THE CLOUD',{size:13,color:C.purple,weight:600,spacing:.6})+text(x+26,858,'The client streams directly to\nFirebase AI Logic.',{size:20,color:C.muted,line:29})
    if(i===1) b+=text(x+26,899,'VALIDATE + ATTRIBUTE',{size:13,color:C.cyan,weight:600,spacing:.6})+text(x+26,936,'Show “On this device” or\n“In the cloud”. Honor the\nlocal-only device setting.',{size:19,color:C.muted,line:28})
    if(i===2) b+=text(x+26,819,'PRIVATE LOCAL PANEL',{size:13,color:C.green,weight:600,spacing:.6})+text(x+26,858,'Cloud voice stops before analysis.\nScreen content stays on the\ncapturing device.',{size:19,color:C.muted,line:28})
  })
  return {svg:frame(diagram,w,h,b),width:w,height:h}
}
function kiro(diagram) {
  const w=1400,h=1000, xs=[58,382,706,1030], bw=280
  let b=''
  for(let i=0;i<3;i++)b+=route([[xs[i]+bw,285],[xs[i+1],285]])
  b+=route([[1170,360],[1170,682]])
  b+=route([[1030,753],[986,753]])
  b+=route([[706,753],[662,753]])
  b+=route([[382,753],[32,753],[32,184],[846,184],[846,212]],{dashed:true,color:C.green})
  b+=route([[972,504],[1002,504],[1002,302],[1030,302]],{color:C.purple})
  const stages=[
    ['Requirements','User stories and\nacceptance criteria','shield'],
    ['Design','Architecture, invariants\nand shared contracts','layers'],
    ['Tasks','Numbered implementation\nand verification work','check'],
    ['Implementation','Python · TypeScript\nKotlin · shared Swift','code'],
  ]
  stages.forEach(([title,body,glyph],i)=>{b+=card({x:xs[i],y:212,w:bw,h:170,title,body,eyebrow:'0'+(i+1),glyph,color:i===3?'purple':'cyan'})})
  b+=rect(58,436,914,156,'#0b1421',C.line,18)
  b+=text(82,468,'PERSISTENT DEVELOPMENT CONTEXT',{size:13,color:C.purple,weight:600,spacing:1})
  b+=text(82,510,'Steering',{size:24,weight:600})+text(82,543,'Product + privacy + parity',{size:17,color:C.muted})
  b+=text(376,510,'MCP tools',{size:24,weight:600})+text(376,543,'Firebase + diagnostics + browser',{size:17,color:C.muted})
  b+=text(714,510,'Shared fixtures',{size:24,weight:600})+text(714,543,'One cross-client contract',{size:17,color:C.muted})
  b+=card({x:1030,y:682,w:bw,h:170,title:'Event hooks',body:'Save + completion\nAffected-suite selection',eyebrow:'Automate',color:'amber',glyph:'branch'})
  b+=card({x:706,y:682,w:bw,h:170,title:'Run the checks',body:'Static · mocked · build\nReal-component checks',eyebrow:'Verify',color:'green',glyph:'check'})
  b+=card({x:382,y:682,w:bw,h:170,title:'Record evidence',body:'Results, scope and\ncheckout fingerprints',eyebrow:'Close the loop',color:'green',glyph:'data'})
  b+=text(62,907,'13 spec sets  ·  5 steering documents  ·  4 event hooks',{size:21,color:C.muted})
  return {svg:frame(diagram,w,h,b),width:w,height:h}
}

await mkdir(output,{recursive:true})
const reports=[]
for(const diagram of catalog) {
  const rendered=diagram.kind==='architecture-poster'?architecture(diagram):diagram.kind==='inference-poster'?inference(diagram):diagram.kind==='kiro-poster'?kiro(diagram):diagram.kind==='steps'?steps(diagram):diagram.kind==='sequence'?sequence(diagram):await graph(diagram)
  const target=resolve(output,diagram.id+'.svg')
  if(check) {
    const current=await readFile(target,'utf8')
    if(current!==rendered.svg)throw new Error(diagram.id+' is out of date. Run npm run render.')
  } else await writeFile(target,rendered.svg)
  reports.push({id:diagram.id,width:Math.round(rendered.width),height:Math.round(rendered.height)})
}
console.log(JSON.stringify({mode:check?'check':'render',diagrams:reports.length,dimensions:reports},null,2))
