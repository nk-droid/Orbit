import { readFileSync } from 'node:fs'
import opentype from 'opentype.js'
import { brandIcon, brandFor } from './brand-icons.mjs'

// Bundled font outlines keep typography consistent in Markdown, browsers and exports.
const fontRoot = new URL('../../shared/design/fonts/', import.meta.url)
function loadFont(name) {
  const bytes = readFileSync(new URL(name, fontRoot))
  return opentype.parse(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength))
}
const fonts = {
  regular: loadFont('ibm_plex_sans_regular.ttf'),
  medium: loadFont('ibm_plex_sans_medium.ttf'),
}
const glyphs = new Map()
const features = { kerning: true, features: { liga: false, rlig: false } }
export const C = {
  canvas: '#0b0e14', panel: '#161b24', panelEnd: '#121720',
  layer: '#10151d', layerEnd: '#0e131b', line: '#2a3342',
  ink: '#eef3fb', muted: '#b9c5d8', faint: '#8b9ab1', connector: '#c1cde0',
  cyan: '#83b2ff', purple: '#b5a0ff', green: '#6dd6ac', amber: '#ffca80', red: '#ff9aab',
}
export function blend(color, amount = .72, background = C.panel) {
  const hex=color.replace('#','')
  const rgb=[0,2,4].map(i=>parseInt(hex.slice(i,i+2),16))
  const base=[0,2,4].map(i=>parseInt(background.slice(i+1,i+3),16))
  return '#'+rgb.map((c,i)=>Math.round(c+(base[i]-c)*amount).toString(16).padStart(2,'0')).join('')
}
export const xml = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
export const num = n => Math.round(n * 100) / 100
export const clean = s => String(s ?? '').replaceAll('<br/>', '\n').replaceAll('<br>', '\n').replaceAll('<br />', '\n').replaceAll('\u2192', ' to ')
const face = weight => weight >= 500 ? 'medium' : 'regular'
export function resetArtwork() { glyphs.clear() }
export function measure(value, size, weight = 400) {
  return fonts[face(weight)].getAdvanceWidth(clean(value), size, features)
}
export function wrap(value, width, size = 20, weight = 400) {
  return clean(value).split('\n').flatMap(paragraph => {
    const result = []; let line = ''
    for (const word of paragraph.split(/\s+/).filter(Boolean)) {
      if (measure((line ? line + ' ' : '') + word, size, weight) <= width) {
        line += (line ? ' ' : '') + word
        continue
      }
      if (line) result.push(line)
      line = ''
      const chunks=word.includes('/')?word.match(/[^/]*\/|[^/]+$/g):word.includes('_')?word.match(/[^_]*_|[^_]+$/g):[word]
      for (const chunk of chunks) {
        if(line&&measure(line+chunk,size,weight)>width) { result.push(line);line='' }
        if(measure(chunk,size,weight)<=width) {line+=chunk;continue}
        for (const character of chunk) {
          if (line && measure(line + character, size, weight) > width) { result.push(line); line = '' }
          line += character
        }
      }
    }
    if (line) result.push(line)
    return result.length ? result : ['']
  })
}
function glyphPath(fontName, glyph) {
  const id = 'font-' + fontName + '-' + glyph.index
  if (!glyphs.has(id)) {
    const path = glyph.getPath(0, 0, fonts[fontName].unitsPerEm)
    glyphs.set(id, { id, data: path.toPathData(2), bounds: path.getBoundingBox() })
  }
  return glyphs.get(id)
}
export function text(x, y, value, { size = 20, color = C.ink, weight = 400, width, line = size * 1.35, anchor = 'start', spacing = 0 } = {}) {
  const lines = Array.isArray(value) ? value : width ? wrap(value, width, size, weight) : clean(value).split('\n')
  const fontName = face(weight), font = fonts[fontName], scale = size / font.unitsPerEm
  let body = '', minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
  lines.forEach((label, index) => {
    for(const character of label) {
      if(character.trim()&&font.charToGlyphIndex(character)===0)throw new Error('Missing font glyph: '+character+' in '+label)
    }
    const advance = measure(label, size, weight) + Math.max(0, [...label].length - 1) * spacing
    let pen = x - (anchor === 'middle' ? advance / 2 : anchor === 'end' ? advance : 0)
    const baseline = y + index * line
    let previous
    for (const glyph of font.stringToGlyphs(label, features)) {
      if (previous) pen += font.getKerningValue(previous, glyph) * scale
      const shape = glyphPath(fontName, glyph)
      if (shape.data) {
        minX = Math.min(minX, pen + shape.bounds.x1 * scale)
        maxX = Math.max(maxX, pen + shape.bounds.x2 * scale)
        minY = Math.min(minY, baseline + shape.bounds.y1 * scale)
        maxY = Math.max(maxY, baseline + shape.bounds.y2 * scale)
        body += '<use href="#' + shape.id + '" transform="translate(' + num(pen) + ' ' + num(baseline) + ') scale(' + scale + ')"/>'
      }
      pen += (glyph.advanceWidth || 0) * scale + spacing
      previous = glyph
    }
  })
  const bounds = Number.isFinite(minX) ? [minX, minY, maxX - minX, maxY - minY].map(num).join(' ') : ''
  return '<g fill="' + color + '" data-text="' + xml(lines.join('\n')) + '" data-font-size="' + size + '" data-bounds="' + bounds + '" aria-label="' + xml(lines.join(' ')) + '">' + body + '</g>'
}
export const rect = (x, y, w, h, fill = C.panel, stroke = C.line, radius = 14, extra = '') =>
  '<rect x="' + num(x) + '" y="' + num(y) + '" width="' + num(w) + '" height="' + num(h) + '" rx="' + radius + '" fill="' + fill + '" stroke="' + stroke + '" ' + extra + '/>'
export const circle = (x, y, r, fill, stroke = 'none') =>
  '<circle cx="' + num(x) + '" cy="' + num(y) + '" r="' + r + '" fill="' + fill + '" stroke="' + stroke + '"/>'
export function surface(x, y, w, h, { fill = 'url(#card)', radius = 7, accent = C.purple, layer = false } = {}) {
  let s = ''
  if (!layer) {
    for (const [offset, opacity] of [[3,.22],[1,.14]]) s += rect(x, y + offset, w, h, '#000000', 'none', radius, 'opacity="' + opacity + '"')
  }
  s += rect(x, y, w, h, fill, blend(accent,layer?.5:.66), radius, 'stroke-width="'+(layer?1.5:1.2)+'" data-surface="' + (layer ? 'layer' : 'card') + '"')
  return s
}
export function icon(name, x, y, color = C.cyan, scale = 1) {
  if (Array.isArray(name)) {
    const side=24*scale,grid=name.length>2,size=grid?(side-2)/2:side*.625
    return name.map((brand,index)=>icon(brand,x+(grid?index%2*(size+2):index*(size+3)),y+(grid?Math.floor(index/2)*(size+2):(side-size)/2),color,size/24)).join('')
  }
  const branded = brandIcon(name, x, y, scale)
  if (branded) return branded
  const shapes = {
    // Match the Orbit favicon's geometry, cyan planet/ring and amber satellite.
    orbit: '<g transform="scale(.75)"><circle cx="16" cy="16" r="4.5" fill="#5fdcff" stroke="none"/><ellipse cx="16" cy="16" rx="13" ry="6" transform="rotate(-28 16 16)" stroke="#5fdcff" stroke-width="1.4"/><circle cx="27.5" cy="9.9" r="2" fill="#ffb454" stroke="none"/></g>',
    cloud: '<path d="M7 18h11a4 4 0 0 0 .6-8A7 7 0 0 0 5.1 9 4.5 4.5 0 0 0 7 18Z"/>',
    device: '<rect x="3" y="3" width="14" height="12" rx="2"/><path d="M6 19h8M10 15v4"/><rect x="17" y="9" width="5" height="12" rx="1.5"/>',
    shield: '<path d="m12 2 8 4v6c0 5-8 10-8 10S4 17 4 12V6Z"/><path d="m8 12 3 3 5-6"/>',
    data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
    code: '<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-3-16-2 20"/>',
    check: '<rect x="3" y="3" width="18" height="18" rx="5"/><path d="m7 12 4 4 6-8"/>',
    branch: '<path d="M5 3v12c0 4 5 5 7 5M5 8c0 4 13 1 13 7"/><circle cx="5" cy="3" r="2"/><circle cx="18" cy="17" r="2"/><circle cx="14" cy="20" r="2"/>',
    user: '<circle cx="12" cy="7" r="4"/><path d="M4 22v-3a8 8 0 0 1 16 0v3"/>',
    layers: '<path d="m12 2 11 6-11 6L1 8Zm-9 11 9 5 9-5M3 18l9 5 9-5"/>',
    api: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M2 9h20m-15 4-3 2 3 2m10-4 3 2-3 2M9 6.5h.1m3 0h.1"/>',
    browser: '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M2 8h20M5 5.5h.1m3 0h.1m3 0h.1m-4 7 3 7 2-3 3-2Z"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    document: '<path d="M5 2h9l5 5v15H5Zm9 0v6h5M8 12h8m-8 4h8m-8 3h5"/>',
    mail: '<rect x="2" y="5" width="20" height="15" rx="2"/><path d="m3 7 9 7 9-7"/>',
    terminal: '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="m6 8 4 4-4 4m7 0h5"/>',
    checklist: '<rect x="5" y="3" width="15" height="19" rx="2"/><path d="M9 3V1h7v4H9m-1 6 2 2 3-4m2 2h2m-9 6 2 2 3-4m2 2h2"/>',
    network: '<circle cx="12" cy="4" r="3"/><circle cx="4" cy="19" r="3"/><circle cx="20" cy="19" r="3"/><path d="m10.5 6.5-5 10m8-10 5 10M7 19h10"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 10v7m0-11h.1"/>',
    search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
    chip: '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M8 1v4m4-4v4m4-4v4M8 19v4m4-4v4m4-4v4M1 8h4m-4 4h4m-4 4h4m14-8h4m-4 4h4m-4 4h4"/>',
  }
  return '<g data-icon="'+name+'" data-icon-region="'+[x,y,24*scale,24*scale].join(' ')+'"><g transform="translate(' + num(x) + ' ' + num(y) + ') scale(' + scale + ')" color="' + color + '" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">' + (shapes[name] || shapes.layers) + '</g></g>'
}
export function iconFor(value) {
  const branded = brandFor(value)
  if (branded) return branded
  const s=String(value).toLowerCase()
  if(/\.(py|ts|tsx|kt|swift|mjs)\b/.test(s))return 'code'
  if(/auth|permission|approve|approval|consent|policy|guard|verify|validat|protect|shield/.test(s))return 'shield'
  if(/sqlite|database|storage|outbox|cache|persist|memory|receipt/.test(s))return 'data'
  if(/nano|foundation|systemlanguagemodel|local model|local inference|fastvlm|litert|on.device|only_on_device/.test(s))return 'chip'
  if(/cloud|gemini live|live session/.test(s))return 'cloud'
  if(/firebase ai|gemini|model|extraction/.test(s))return 'chip'
  if(/browser|chrome|playwright|web page|snapshot/.test(s))return 'browser'
  if(/remind|time|clock|snooze|delay|expiry|expired|standby/.test(s))return 'clock'
  if(/mail|gmail/.test(s))return 'mail'
  if(/github|git repo|branch|revision/.test(s))return 'branch'
  if(/task|checklist|plan|workflow|check/.test(s))return 'checklist'
  if(/client|device|android|macos|ios|screen|capture|local panel/.test(s))return 'device'
  if(/user|you\b|human|sign in|signed in/.test(s))return 'user'
  if(/fastapi|\/api|rest|endpoint|gateway|transport|connect|server/.test(s))return 'api'
  if(/\.py\b|\.ts\b|\.swift\b|code|implement|parser|render/.test(s))return 'code'
  if(/document|card|notion|text|draft|evidence|report/.test(s))return 'document'
  if(/tool|dispatch|parallel|routing|route|network|mcp|service/.test(s))return 'network'
  if(/search|find|resolve/.test(s))return 'search'
  return 'layers'
}
export function tone(value) {
  const s = String(value).toLowerCase()
  if (/failure|failed|reject|invalid|unauthorized|forbidden|unknown|unavailable|error|cancel|expired|stale/.test(s)) return 'red'
  if (/decision|approval|consent|choose|review|permission|confirm|ready local|valid occurrence|verified\?/.test(s)) return 'amber'
  if (/firebase ai|gemini|model|live |inference|foundation|nan[o]|llm|tts/.test(s)) return 'purple'
  if (/sqlite|cache|outbox|memory|store|receipt|database|encrypt|private|succeed|complete|validated|on this device/.test(s)) return 'green'
  return 'cyan'
}
function arrow(point, toward, color, width, side) {
  const angle = Math.atan2(point[1] - toward[1], point[0] - toward[0])
  const length = width < 1.6 ? 7 : 11
  const halfWidth = width < 1.6 ? 3.2 : 5
  const c = Math.cos(angle), s = Math.sin(angle)
  const p1 = [point[0] - length*c + halfWidth*s, point[1] - length*s - halfWidth*c]
  const p2 = [point[0] - length*c - halfWidth*s, point[1] - length*s + halfWidth*c]
  const vertices=[p1,point,p2].map(p=>p.map(num))
  return '<path data-arrowhead="'+vertices.map(p=>p.join(',')).join(' ')+'" data-arrow-side="'+side+'" d="M' + vertices[0].join(' ') + 'L' + vertices[1].join(' ') + 'L' + vertices[2].join(' ') + 'Z" fill="' + color + '" stroke="'+C.canvas+'" stroke-width="1.5" stroke-linejoin="round" paint-order="stroke fill"/>'
}
export function route(points, { color = C.connector, dashed = false, bidirectional = false, width = 2.2, clearance = 5, arrowheads = true, target } = {}) {
  if (points.length < 2) return ''
  const logicalPoints = points.filter((p,i) => !i || p[0] !== points[i-1][0] || p[1] !== points[i-1][1])
  if (logicalPoints.length < 2) return ''
  // Keep the logical endpoints attached while exposing the arrowheads outside cards.
  const routePoints=logicalPoints.map(p=>[...p])
  if(target)routePoints[routePoints.length-1]=[...target]
  const trim=(index,neighbor)=>{
    const p=routePoints[index],n=routePoints[neighbor],distance=Math.hypot(p[0]-n[0],p[1]-n[1])
    const gap=Math.min(clearance,Math.max(0,distance-(width<1.6?9:15)))
    routePoints[index]=[p[0]+(n[0]-p[0])*gap/distance,p[1]+(n[1]-p[1])*gap/distance]
  }
  if(arrowheads)trim(routePoints.length-1,routePoints.length-2)
  if(arrowheads&&bidirectional)trim(0,1)
  let d = 'M' + routePoints[0].map(num).join(' ')
  for (let i=1; i<routePoints.length-1; i++) {
    const prev=routePoints[i-1], p=routePoints[i], next=routePoints[i+1]
    const a=Math.hypot(p[0]-prev[0],p[1]-prev[1]), b=Math.hypot(next[0]-p[0],next[1]-p[1]), r=Math.min(3,a/2,b/2)
    const enter=[p[0]-(p[0]-prev[0])*r/a,p[1]-(p[1]-prev[1])*r/a]
    const leave=[p[0]+(next[0]-p[0])*r/b,p[1]+(next[1]-p[1])*r/b]
    d+='L'+enter.map(num).join(' ')+'Q'+p.map(num).join(' ')+' '+leave.map(num).join(' ')
  }
  d+='L'+routePoints.at(-1).map(num).join(' ')
  const attrs=' fill="none" stroke-linecap="round" stroke-linejoin="round"'
  if(dashed&&color===C.connector)color=C.cyan
  return '<g data-connector="' + logicalPoints.map(p => p.map(num).join(',')).join(' ') + '" data-rendered-connector="'+routePoints.map(p=>p.map(num).join(',')).join(' ')+'">' +
    '<path d="'+d+'"'+attrs+' stroke="'+C.canvas+'" stroke-width="'+(width+2.5)+'" stroke-opacity=".96"/>'+
    '<path d="'+d+'"'+attrs+' stroke="'+color+'" stroke-width="'+width+'"'+(dashed?' stroke-dasharray="5 5"':'')+'/>'+
    (arrowheads?arrow(routePoints.at(-1),routePoints.at(-2),color,width,'target')+(bidirectional?arrow(routePoints[0],routePoints[1],color,width,'source'):''):'')+'</g>'
}
export function pill(x, y, label, color = C.cyan, { size = 12, pad = 11 } = {}) {
  const spacing=.65, w=measure(label,size,500)+label.length*spacing+pad*2
  return rect(x,y,w,27,C.panel,blend(color,.6),5)+text(x+pad,y+18,label,{size,color,weight:500,spacing})
}
export function card({x,y,w,h,title,body='',eyebrow='',color='cyan',glyph,number,compact=false,brands=[]}) {
  const accent=C[color] || color
  let s=surface(x,y,w,h,{accent,radius:7})
  if(eyebrow) {
    s+=rect(x+1,y+1,w-2,31,blend(accent,.9),'none',6)
    s+='<path d="M'+x+' '+(y+33)+'H'+(x+w)+'" stroke="'+blend(accent,.62)+'" stroke-width="1"/>'
    s+=text(x+w/2,y+22,eyebrow.toUpperCase(),{size:11.5,color:accent,weight:500,spacing:.6,anchor:'middle'})
  }
  const ty=y+(compact?30:eyebrow?66:42),titleSize=compact?21:number?24:22
  s+=icon(brandFor(title)||glyph||iconFor(title),x+(compact?14:20),y+(compact?12:eyebrow?45:20),C.ink,compact?1:1.4)
  const titleLines=wrap(title,w-(compact?66:88),titleSize,500)
  s+=text(x+(compact?52:70),ty,titleLines,{size:titleSize,weight:500,line:29})
  if(body) {
    const bodySize=compact?16:19,line=compact?22:26
    const lines=wrap(body,w-(compact?28:44),bodySize), baseline=compact?y+62:ty+titleLines.length*29+12
    if(baseline+(lines.length-1)*line+6>y+h-10) throw new Error('Card text exceeds its bounds: '+title+' needs '+Math.ceil(baseline-y+(lines.length-1)*line+16)+' px; has '+h)
    s+=text(x+(compact?14:22),baseline,lines,{size:bodySize,color:C.muted,line})
  }
  brands.forEach((name,index)=>{s+=icon(name,x+22+index*32,y+h-34,C.ink,22/24)})
  return '<g data-card="'+xml(title)+'" data-region="'+[x,y,w,h].join(' ')+'">'+s+'</g>'
}
export function frame(diagram,w,h,body,{subtitle=diagram.subtitle,footer=diagram.footer}={}) {
  const titleSize=34, titleLines=wrap(diagram.title,w-150,titleSize,500)
  const top=68+titleLines.length*42
  let result='<svg xmlns="http://www.w3.org/2000/svg" width="'+num(w)+'" height="'+num(h)+'" viewBox="0 0 '+num(w)+' '+num(h)+'" role="img" aria-labelledby="title description">\n'+
    '<title id="title">'+xml(diagram.title)+'</title><desc id="description">'+xml(diagram.description || diagram.subtitle)+'</desc>\n'+
    '<defs><!--font-outlines--><linearGradient id="card" x1="0" y1="0" x2="0" y2="1"><stop stop-color="'+C.panel+'"/><stop offset="1" stop-color="'+C.panelEnd+'"/></linearGradient>'+
    '<linearGradient id="layer" x1="0" y1="0" x2="0" y2="1"><stop stop-color="'+C.layer+'"/><stop offset="1" stop-color="'+C.layerEnd+'"/></linearGradient></defs>\n'+
    rect(0,0,w,h,C.canvas,'none',0)+rect(1,1,w-2,h-2,'none',C.line,4)+
    icon('orbit',w-74,34,'#5fdcff',1.3)+text(w/2,37,diagram.category.toUpperCase(),{size:11,color:C.purple,weight:500,spacing:1.65,anchor:'middle'})+
    text(w/2,84,titleLines,{size:titleSize,weight:500,line:42,anchor:'middle'})+
    text(w/2,top+6,subtitle,{size:17,color:C.muted,width:w-110,line:24,anchor:'middle'})+
    '<path d="M44 '+(top+45)+'H'+(w-44)+'" stroke="'+C.line+'" stroke-opacity=".7"/>\n'+body+'\n'+
    '<path d="M44 '+(h-49)+'H'+(w-44)+'" stroke="'+C.line+'" stroke-opacity=".7"/>'+
    text(44,h-25,footer || 'Orbit · '+diagram.category,{size:11.5,color:C.faint,width:w-90,line:17})+'</svg>\n'
  result=result.replace('<!--font-outlines-->',[...glyphs.values()].map(g=>'<path id="'+g.id+'" d="'+g.data+'"/>').join(''))
  return result
}
