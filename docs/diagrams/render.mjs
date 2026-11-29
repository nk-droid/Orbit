import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import ELK from 'elkjs/lib/elk.bundled.js'
import { C, measure, wrap, text, rect, circle, tone, route, pill, card, frame, resetArtwork, surface, icon, iconFor, blend } from './artwork.mjs'
import { graph } from './flow-layout.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const output = resolve(here, '../assets/diagrams')
const catalog = JSON.parse(await readFile(resolve(here, 'catalog.json'), 'utf8'))
const check = process.argv.includes('--check')
const elk = new ELK()
function sequence(diagram) {
  const w=1120,left=100,cardWidth=976
  let y=190,body='',step=0
  for(const [index,event] of diagram.events.entries()) {
    const note=event.kind==='note',context=event.context?.join(' / ')
    const contextLines=context?wrap(context,cardWidth-94,14):[]
    const lines=wrap(event.text,cardWidth-94,note?17:21)
    const from=note?'':diagram.actors[event.from],to=note?'':diagram.actors[event.to]
    const headerLines=wrap(note?'NOTE':from+'  →  '+to,cardWidth-94,15.5,500)
    const h=note?lines.length*24+34:18+headerLines.length*20+8+(contextLines.length?contextLines.length*19+7:0)+lines.length*28+19
    const color=note?C.amber:event.delivery==='lost'?C.red:C[tone(from)]
    if(index<diagram.events.length-1)body+='<path d="M61 '+(y+27)+'V'+(y+h+18)+'" stroke="'+C.line+'" stroke-width="1.5"/>'
    if(note)body+=circle(61,y+22,3,C.amber)
    else {
      step++
      body+=rect(46,y+9,30,30,C.layer,C.line,9)
      body+=text(61,y+29,String(step).padStart(2,'0'),{size:11.5,color:C.muted,weight:500,anchor:'middle'})
    }
    body+='<g data-message="'+(note?'note':step)+'" data-region="'+[left,y,cardWidth,h].join(' ')+'">'
    body+=surface(left,y,cardWidth,h,{fill:note?blend(C.amber,.92):'url(#card)',accent:note?C.amber:C.purple,radius:7})
    body+=icon(note?'info':iconFor(from),left+22,y+18,C.ink,note?1.1:1.4)
    let ty=y+29
    if(!note) {
      if(headerLines.length===1) {
        const arrowX=left+72+measure(from,15.5,500)+14
        body+=text(left+72,ty,from,{size:15.5,color:event.delivery==='lost'?C.red:C.ink,weight:500})
        body+=route([[arrowX,ty-5],[arrowX+20,ty-5]],{width:1.4,clearance:0})
        body+=text(arrowX+33,ty,to,{size:15.5,color:C.ink,weight:500})
      } else body+=text(left+72,ty,headerLines,{size:15.5,color:C.ink,weight:500,line:20})
    }
    ty+=headerLines.length*20+8
    if(contextLines.length){body+=text(left+72,ty,contextLines,{size:14,color:C.amber,line:19});ty+=contextLines.length*19+7}
    body+=text(left+72,note?y+26:ty,lines,{size:note?17:21,color:note?C.muted:C.ink,line:note?24:28})
    body+='</g>'
    y+=h+16
  }
  const h=y+60
  return {svg:frame(diagram,w,h,body),width:w,height:h,events:diagram.events.length}
}
function steps(diagram) {
  const w=1280,h=1016,boxW=552,boxH=220,x=[52,676],y=[208,464,720]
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
  const w=1280,h=960
  let b=''
  b+=route([[344,280],[416,280],[416,304],[448,304]],{bidirectional:true})
  b+=route([[344,334],[392,334],[392,491],[448,491]])
  b+=route([[344,392],[368,392],[368,713],[448,713]],{bidirectional:true})
  b+=route([[778,680],[810,680],[810,518],[864,518]])
  b+=route([[778,754],[864,754]])
  b+=card({x:48,y:232,w:296,h:196,title:'Your Orbit clients',body:'Web · Android\nmacOS · iPhone / iPad',eyebrow:'One workspace',color:'cyan',glyph:'device',brands:['react','android','apple']})
  b+=card({x:448,y:220,w:330,h:168,title:'Firebase AI Logic',body:'Gemini Live + App Check\nVoice, text and tool events',eyebrow:'Conversation',color:'purple',glyph:'cloud'})
  b+=card({x:448,y:426,w:330,h:130,title:'Firebase Authentication',body:'Verified account identity',eyebrow:'Identity',color:'green'})
  b+=card({x:448,y:626,w:330,h:174,title:'FastAPI',body:'Account data, commands\nand reviewed service actions',eyebrow:'Shared backend',color:'cyan',glyph:'layers'})
  b+=card({x:864,y:426,w:328,h:184,title:'Private SQLite',body:'Reminders · tasks · workflows\nEncrypted memory and tokens',eyebrow:'Persistence',color:'green',glyph:'data'})
  b+=card({x:864,y:650,w:328,h:224,title:'Connected services',body:'Google Workspace\nNotion · GitHub · Maps\nIsolated Playwright browser',eyebrow:'Approved operations',color:'amber',glyph:'shield',brands:['google','notion','github','maps','playwright']})
  b+=pill(864,220,'SHARED ACCOUNT',C.cyan)
  b+=text(864,286,'Start on one device.\nReview on another.',{size:26,weight:600,line:36})
  b+=text(48,501,'Live connects directly to Firebase.\nFastAPI coordinates your data\nand approved actions.',{size:19,color:C.muted,line:28})
  b+=pill(448,580,'LOCAL TASKS RUN ON THE CLIENT',C.green)
  return {svg:frame(diagram,w,h,b),width:w,height:h}
}
function inference(diagram) {
  const w=1280,h=1080,xs=[52,428,888],widths=[340,424,340]
  let b=''
  const panels=[
    {label:'01  CONVERSATION',color:'purple',intro:'Voice, typed turns and tools',cards:[
      {title:'Gemini Live',body:'Cloud conversation through\nFirebase AI Logic + App Check',glyph:'cloud',y:310,h:176},
      {title:'Speech + captions',body:'Audio, transcription and\nfunction-call events',glyph:'layers',y:556,h:164},
    ]},
    {label:'02  SHORT TASKS',color:'cyan',intro:'Memory, summaries, drafts and titles',cards:[
      {title:'Check the local route',body:'Model readiness + input budget\nPer-device cloud setting',glyph:'branch',y:310,h:176},
      {title:'On this device',body:'Gemini Nano or native\nApple Foundation Models',glyph:['gemini','apple'],color:'green',y:536,h:128},
      {title:'Cloud when permitted',body:'Firebase AI Logic task model\nLocal readiness or size needs it;\ntask and device permission apply.',glyph:'firebase',color:'purple',y:706,h:152},
    ]},
    {label:'03  SCREEN AWARENESS',color:'green',intro:'Web, Android and macOS',cards:[
      {title:'Your approval',body:'Review screen access and\nchoose the OS source',glyph:'shield',y:310,h:176},
      {title:'Local models only',body:'Nano · FastVLM · Mac OCR\n+ Apple Foundation Models',glyph:['gemini','apple'],y:556,h:164},
    ]},
  ]
  panels.forEach((p,i)=>{
    const x=xs[i],pw=widths[i],inset=i===1?56:16,cardWidth=pw-inset-16,center=x+inset+cardWidth/2
    b+=surface(x,204,pw,802,{fill:'url(#layer)',layer:true,radius:7,accent:C[p.color]})
    b+='<path d="M'+(x+1)+' 258H'+(x+pw-1)+'" stroke="'+blend(C[p.color],.5)+'" stroke-width="1"/>'
    b+=text(x+pw/2,243,p.label,{size:16,color:C[p.color],weight:600,spacing:.45,anchor:'middle'})
    b+=text(x+24,276,p.intro,{size:17,color:C.muted,width:pw-48,line:24})
    for(let j=0;j<p.cards.length-1;j++){
      const a=p.cards[j],n=p.cards[j+1]
      b+=route([[center,a.y+a.h],[center,n.y]],{color:C[p.color],dashed:i===1&&j===1})
    }
    if(i===1) {
      b+=route([[x+inset,418],[x+20,418],[x+20,782],[x+inset,782]],{color:C.purple})
      b+=text(center+14,520,'Ready + within budget',{size:13.5,color:C.muted})
      b+=text(center+14,691,'Permitted fallback',{size:13.5,color:C.muted})
    }
    p.cards.forEach(c=>{b+=card({...c,x:x+inset,w:cardWidth,color:c.color||p.color})})
    if(i===0) b+=text(x+26,798,'LIVE USES THE CLOUD',{size:13,color:C.purple,weight:600,spacing:.6})+text(x+26,835,'The client streams directly to\nFirebase AI Logic.',{size:20,color:C.muted,line:29})
    if(i===1) b+=text(x+26,891,'VALIDATE + ATTRIBUTE',{size:13,color:C.cyan,weight:600,spacing:.6})+text(x+26,923,'Show “On this device” or\n“In the cloud”. Honor the\nlocal-only device setting.',{size:19,color:C.muted,line:26})
    if(i===2) b+=text(x+26,798,'PRIVATE LOCAL PANEL',{size:13,color:C.green,weight:600,spacing:.6})+text(x+26,835,'Cloud voice stops before analysis.\nScreen content stays on the\ncapturing device.',{size:19,color:C.muted,line:28})
  })
  return {svg:frame(diagram,w,h,b),width:w,height:h}
}
function kiro(diagram) {
  const w=1280,h=932,xs=[52,352,652,952],bw=276
  let b=''
  for(let i=0;i<3;i++)b+=route([[xs[i]+bw,285],[xs[i+1],285]])
  b+=route([[1090,386],[1090,644]])
  b+=route([[952,731],[928,731]])
  b+=route([[652,731],[628,731]])
  b+=route([[352,731],[28,731],[28,187],[790,187],[790,212]],{dashed:true,color:C.cyan})
  b+=route([[928,508],[1000,508],[1000,386]],{color:C.purple})
  const stages=[
    ['Requirements','User stories and\nacceptance criteria','kiro'],
    ['Design','Architecture, invariants\nand shared contracts','kiro'],
    ['Tasks','Numbered implementation\nand verification work','kiro'],
    ['Implementation','Python · TypeScript\nKotlin · shared Swift','code'],
  ]
  stages.forEach(([title,body,glyph],i)=>{b+=card({x:xs[i],y:212,w:bw,h:174,title,body,eyebrow:'0'+(i+1),glyph,color:i===3?'purple':'cyan',brands:i===3?['python','typescript','kotlin','swift']:[]})})
  b+=surface(52,436,876,145,{fill:'url(#layer)',layer:true,radius:7})
  b+=text(490,468,'PERSISTENT DEVELOPMENT CONTEXT',{size:15.5,color:C.purple,weight:600,spacing:.55,anchor:'middle'})
  b+='<path d="M53 482H927" stroke="'+blend(C.purple,.5)+'" stroke-width="1"/>'
  b+=card({x:68,y:491,w:268,h:80,title:'Steering',body:'Product + privacy + parity',glyph:'shield',color:'purple',compact:true})
  b+=card({x:352,y:491,w:268,h:80,title:'MCP tools',body:'Firebase + diagnostics + browser',glyph:'network',color:'purple',compact:true})
  b+=card({x:636,y:491,w:268,h:80,title:'Shared fixtures',body:'One cross-client contract',glyph:'checklist',color:'purple',compact:true})
  b+=card({x:952,y:644,w:bw,h:174,title:'Event hooks',body:'Save + completion\nAffected-suite selection',eyebrow:'Automate',color:'amber',glyph:'branch'})
  b+=card({x:652,y:644,w:bw,h:174,title:'Run the checks',body:'Static · mocked · build\nReal-component checks',eyebrow:'Verify',color:'green',glyph:'check'})
  b+=card({x:352,y:644,w:bw,h:174,title:'Record evidence',body:'Results, scope and\ncheckout fingerprints',eyebrow:'Close the loop',color:'green',glyph:'data'})
  b+=text(52,858,'13 spec sets  ·  5 steering documents  ·  4 event hooks',{size:19,color:C.muted})
  return {svg:frame(diagram,w,h,b),width:w,height:h}
}

await mkdir(output,{recursive:true})
const reports=[]
const selected=process.argv.find(arg=>arg.startsWith('--only='))?.slice(7).split(',')
for(const diagram of catalog.filter(d=>!selected||selected.includes(d.id))) {
  resetArtwork()
  const rendered=diagram.kind==='architecture-poster'?architecture(diagram):diagram.kind==='inference-poster'?inference(diagram):diagram.kind==='kiro-poster'?kiro(diagram):diagram.kind==='steps'?steps(diagram):diagram.kind==='sequence'?sequence(diagram):await graph(diagram,elk)
  const target=resolve(output,diagram.id+'.svg')
  if(check) {
    const current=await readFile(target,'utf8')
    if(current!==rendered.svg)throw new Error(diagram.id+' is out of date. Run npm run render.')
  } else await writeFile(target,rendered.svg)
  reports.push({id:diagram.id,width:Math.round(rendered.width),height:Math.round(rendered.height)})
}
console.log(JSON.stringify({mode:check?'check':'render',diagrams:reports.length,dimensions:reports},null,2))
