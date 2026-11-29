import { C, clean, measure, wrap, text, rect, circle, surface, route, frame, xml, tone, icon, iconFor, blend } from './artwork.mjs'
import { createRouter, intersects } from './routing.mjs'

const layoutOptions=(state,bound=3)=>({
  'elk.algorithm':'layered','elk.direction':'DOWN','elk.edgeRouting':'ORTHOGONAL',
  'elk.padding':'[top=18,left=18,bottom=18,right=18]','elk.spacing.nodeNode':'36',
  'elk.layered.spacing.nodeNodeBetweenLayers':'64','elk.spacing.edgeEdge':'22',
  'elk.spacing.edgeNode':'28','elk.layered.spacing.edgeNodeBetweenLayers':'24',
  'elk.spacing.nodeSelfLoop':'28',
  'elk.layered.layering.strategy':'COFFMAN_GRAHAM','elk.layered.layering.coffmanGraham.layerBound':String(bound),
  'elk.layered.nodePlacement.strategy':'NETWORK_SIMPLEX','elk.layered.mergeEdges':'false',
  'elk.layered.cycleBreaking.strategy':state?'DFS_NODE_ORDER':'GREEDY','elk.randomSeed':'42',
})
const nodeShape=n=>({id:n.id,width:n.width,height:n.height,layoutOptions:n.id==='start'?{'elk.layered.layering.layerConstraint':'FIRST'}:n.id==='end'?{'elk.layered.layering.layerConstraint':'LAST'}:{}})
const nodePoints=section=>[section.startPoint,...(section.bendPoints||[]),section.endPoint].map(p=>[p.x,p.y])
function edgeShape(e,compact) {
  const value=compact?String(e.number):e.label, lines=e.label?wrap(value,174,14.5):[]
  return {
    id:e.id,sources:[e.from],targets:[e.to],
    labels:lines.length?[{text:value,width:compact?28:Math.max(...lines.map(l=>measure(l,14.5)))+18,height:compact?28:lines.length*20+12,layoutOptions:{'elk.edgeLabels.inline':'false'}}]:[],
  }
}
function markerPosition(paths,blockers,used,otherPaths) {
  const segments=paths.flatMap(path=>path.slice(1).map((end,i)=>({start:path[i],end,length:Math.hypot(end[0]-path[i][0],end[1]-path[i][1])}))).sort((a,b)=>b.length-a.length)
  for(const segment of segments)for(const t of [.5,.3,.7,.15,.85])for(const offset of [0,24,-24,38,-38]) {
    const anchor=[segment.start[0]+(segment.end[0]-segment.start[0])*t,segment.start[1]+(segment.end[1]-segment.start[1])*t]
    const vertical=Math.abs(segment.start[0]-segment.end[0])<.1
    const x=anchor[0]+(vertical?offset:0)-14
    const y=anchor[1]+(vertical?0:offset)-14
    const box={x,y,width:28,height:28}
    if(segment.length<42)continue
    if([...blockers,...used].some(r=>x<r.x+r.width+5&&x+28>r.x-5&&y<r.y+r.height+5&&y+28>r.y-5))continue
    if(otherPaths.some(path=>path.slice(1).some((end,i)=>intersects(path[i],end,box,2))))continue
    if(offset)box.leader=[anchor,vertical?[x+(offset>0?0:28),anchor[1]]:[anchor[0],y+(offset>0?0:28)]]
    used.push(box);return box
  }
  throw new Error('Cannot place a connection marker without overlapping a component')
}
function legend(entries,width,y) {
  if(!entries.length)return {body:'',height:0}
  const gap=34,cell=(width-128-gap)/2
  let body=''
  let cursor=y+58
  for(let i=0;i<entries.length;i+=2) {
    const pair=entries.slice(i,i+2).map(e=>({...e,lines:wrap(e.label,cell-44,18)}))
    const height=Math.max(...pair.map(e=>e.lines.length*25+14),42)
    pair.forEach((e,column)=>{
      const x=64+column*(cell+gap)
      body+=rect(x,cursor,28,28,C.panel,blend(C.purple,.6),5)
      body+=text(x+14,cursor+19,String(e.number),{size:13.5,color:C.purple,weight:500,anchor:'middle'})
      body+=text(x+43,cursor+21,e.lines,{size:18,color:C.muted,line:25})
    })
    cursor+=height
  }
  const height=cursor-y+14
  const background=surface(44,y,width-88,height,{fill:'url(#layer)',layer:true,radius:7})+
    '<path d="M44 '+(y+43)+'H'+(width-44)+'" stroke="'+blend(C.purple,.5)+'" stroke-width="1"/>'+
    text(width/2,y+29,'CONNECTION LABELS',{size:15,color:C.purple,weight:500,anchor:'middle',spacing:.4})
  return {body:background+body,height}
}
async function groupedLayout(nodes,entries,groups,state,elk) {
  // Independent layer layouts keep feedback edges from stretching their containers.
  const owner=new Map(nodes.map(n=>[n.id,n.group?groups.get(n.group).id:n.id]))
  const local=new Map()
  for(const group of groups.values()) {
    const ownEntries=entries.filter(e=>owner.get(e.from)===group.id&&owner.get(e.to)===group.id)
    const layout=await elk.layout({
      id:group.id,layoutOptions:{...layoutOptions(state,2),'elk.padding':'[top=64,left=22,bottom=22,right=22]','elk.aspectRatio':'1.1','elk.separateConnectedComponents':'false','elk.spacing.nodeNode':'36','elk.layered.spacing.nodeNodeBetweenLayers':'52'},
      children:group.nodes.map(nodeShape),edges:ownEntries.map(e=>edgeShape(e,true)),
    })
    local.set(group.id,layout)
  }
  const groupNodes=[...groups.values()].map(g=>{
    const l=local.get(g.id)
    return {id:g.id,width:Math.max(l.width,measure(g.label,16,500)+44),height:l.height}
  })
  const rootNodes=nodes.filter(n=>!n.group).map(nodeShape)
  const children=state?[...rootNodes,...groupNodes]:[...groupNodes,...rootNodes]
  const pairs=new Map()
  for(const e of entries) {
    const from=owner.get(e.from),to=owner.get(e.to)
    if(from!==to&&!pairs.has(from+'|'+to))pairs.set(from+'|'+to,{id:'root-edge-'+pairs.size,sources:[from],targets:[to]})
  }
  let root=await elk.layout({id:'root',layoutOptions:{...layoutOptions(true,3),'elk.spacing.nodeNode':'48','elk.layered.spacing.nodeNodeBetweenLayers':'76'},children,edges:[...pairs.values()]})
  if(root.width>1180)root=await elk.layout({id:'root',layoutOptions:{...layoutOptions(true,1),'elk.spacing.nodeNode':'48','elk.layered.spacing.nodeNodeBetweenLayers':'76'},children,edges:[...pairs.values()]})
  const placed=[],layers=[],localEdges=new Map()
  for(const item of root.children) {
    const group=[...groups.values()].find(g=>g.id===item.id)
    if(!group) {placed.push(item);continue}
    const l=local.get(item.id),shift=(item.width-l.width)/2
    layers.push({...item,label:group.label})
    for(const child of l.children) {
      const value={...child,x:child.x+item.x+shift,y:child.y+item.y}
      placed.push(value)
    }
    for(const edge of l.edges||[])localEdges.set(edge.id,{...edge,origin:{x:item.x+shift,y:item.y}})
  }
  const headers=layers.map(l=>{
    const width=Math.min(l.width-28,measure(l.label,16,500)+24)
    return {x:l.x+(l.width-width)/2,y:l.y+9,width,height:34}
  })
  const router=createRouter(placed,headers,root.width,root.height)
  const routed=[]
  for(const e of entries) {
    const localEdge=localEdges.get(e.id)
    if(localEdge) {
      routed.push({...e,paths:(localEdge.sections||[]).map(s=>nodePoints(s).map(p=>[p[0]+localEdge.origin.x,p[1]+localEdge.origin.y])),labels:(localEdge.labels||[]).map(l=>({...l,x:l.x+localEdge.origin.x,y:l.y+localEdge.origin.y}))})
    } else routed.push({...e,paths:[router(e.from,e.to)],labels:[]})
  }
  const used=routed.flatMap(e=>e.labels)
  for(const e of routed)if(e.label&&!e.labels.length)e.labels=[markerPosition(e.paths,[...placed,...headers],used,routed.filter(other=>other.id!==e.id).flatMap(other=>other.paths))]
  return {width:root.width,height:root.height,placed,layers,routed,compact:true}
}

function terminalJunctions(layout,nodes) {
  const junctions=[]
  for(const node of nodes.filter(n=>n.point==='end'&&!n.group)) {
    const end=layout.placed.find(p=>p.id===node.id)
    const incoming=layout.routed.filter(e=>e.to===node.id)
    if(incoming.length<2||!incoming.every(e=>Math.abs(e.paths.at(-1).at(-1)[1]-end.y)<.1))continue
    // All incoming flows share the same terminal marker. Join their shafts
    // before it so a single complete arrowhead shows the common destination.
    end.y+=40
    const junction={x:end.x+node.width/2,y:end.y-28,targetY:end.y+5,ports:[]}
    for(const edge of incoming) {
      const path=edge.paths.at(-1),endpoint=path.at(-1)
      endpoint[1]+=40
      junction.ports.push(endpoint[0])
      edge.terminalJunction=junction
    }
    layout.height=Math.max(layout.height,end.y+node.height+18)
    junctions.push(junction)
  }
  return junctions
}

export async function graph(diagram,elk) {
  const state=diagram.nodes.some(n=>n.point==='start')
  const nodes=diagram.nodes.map(n=>{
    const parts=clean(n.label).split('\n')
    let title=parts.shift(),detail=parts.join(' · ')
    if(title.length>68&&title.includes(':')) {const split=title.indexOf(':');detail=title.slice(split+1).trim()+(detail?' · '+detail:'');title=title.slice(0,split)}
    const host=title.match(/^([\w.-]+\.[A-Za-z]+\/)/)?.[1]
    const tokenWidth=Math.ceil((Math.max(...title.split(/[\s/_]+/).map(token=>measure(token,20,500)))+82)/4)*4
    const width=n.point?32:Math.max(state?244:276,tokenWidth,host?Math.ceil((measure(host,20,500)+82)/4)*4:0)
    const titles=wrap(title,width-82,20,500),details=detail?wrap(detail,width-40,17):[]
    const height=n.point?32:Math.max(90,22+titles.length*25+(details.length?12+details.length*23:0)+20)
    return {...n,title,detail,titles,details,width,height,tone:n.tone||(n.decision?'amber':tone(title))}
  })
  const groups=new Map()
  for(const n of nodes)if(n.group){if(!groups.has(n.group))groups.set(n.group,{id:'layer-'+groups.size,label:n.group,nodes:[]});groups.get(n.group).nodes.push(n)}
  let number=0
  const entries=diagram.edges.map((e,i)=>({...e,id:'e'+i,number:e.label?++number:undefined}))
  let layout
  if(groups.size)layout=await groupedLayout(nodes,entries,groups,state,elk)
  else {
    const run=(compact,bound=3)=>elk.layout({id:'root',layoutOptions:layoutOptions(state,bound),children:nodes.map(nodeShape),edges:entries.map(e=>edgeShape(e,compact))})
    let raw=await run(false),compact=false
    if(raw.width>1220){raw=await run(true);compact=true}
    if(raw.width>1220)raw=await run(true,2)
    if(raw.width>1220) {
      const narrow=await run(true,1)
      if(narrow.width<raw.width)raw=narrow
    }
    const map=new Map(entries.map(e=>[e.id,e]))
    layout={width:raw.width,height:raw.height,placed:raw.children,layers:[],compact,routed:(raw.edges||[]).map(e=>({...map.get(e.id),paths:(e.sections||[]).map(nodePoints),labels:e.labels||[]}))}
  }
  const junctions=terminalJunctions(layout,nodes)
  const width=Math.max(1040,layout.width+(groups.size?128:96)),offsetX=(width-layout.width)/2,offsetY=194
  const notes=(diagram.notes||[]).flatMap(n=>wrap(n,width-128,16))
  let body='<g transform="translate('+offsetX+' '+offsetY+')">'
  for(const layer of layout.layers)body+='<g data-layer="'+xml(layer.label)+'" data-region="'+[layer.x,layer.y,layer.width,layer.height].join(' ')+'">'+surface(layer.x,layer.y,layer.width,layer.height,{fill:'url(#layer)',layer:true,radius:7})+'</g>'
  for(const e of layout.routed) {
    body+='<g data-relationship="'+xml(e.from+'|'+e.to)+'">'
    e.paths.forEach((points,index)=>{
      const junction=e.terminalJunction
      body+=route(points,{dashed:e.dashed,bidirectional:e.bidirectional,color:e.color?C[e.color]:C.connector,clearance:nodes.find(n=>n.id===e.to)?.point?0:5,arrowheads:!junction,target:junction&&index===e.paths.length-1?[points.at(-1)[0],junction.y]:undefined})
    })
    body+='</g>'
  }
  for(const junction of junctions) {
    body+=route([[junction.x,junction.y],[junction.x,junction.targetY]])
    body+='<path d="M'+Math.min(...junction.ports)+' '+junction.y+'H'+Math.max(...junction.ports)+'" fill="none" stroke="'+C.connector+'" stroke-width="2.2" stroke-linecap="round"/>'
  }
  for(const layer of layout.layers) {
    const labelWidth=Math.min(layer.width-28,measure(layer.label,16,500)+24)
    body+=rect(layer.x+(layer.width-labelWidth)/2,layer.y+9,labelWidth,34,C.panel,'none',3)
    body+=text(layer.x+layer.width/2,layer.y+32,layer.label,{size:16,color:C.purple,weight:500,anchor:'middle'})
    body+='<path d="M'+(layer.x+1)+' '+(layer.y+48)+'H'+(layer.x+layer.width-1)+'" stroke="'+blend(C.purple,.5)+'" stroke-width="1"/>'
  }
  for(const p of layout.placed) {
    const n=nodes.find(n=>n.id===p.id),color=C[n.tone]
    if(n.point){body+='<g data-node="'+xml(n.id)+'" data-region="'+[p.x,p.y,n.width,n.height].join(' ')+'">'+circle(p.x+16,p.y+16,11,C.canvas,color)+circle(p.x+16,p.y+16,n.point==='end'?6:3.5,color)+'</g>';continue}
    body+='<g data-node="'+xml(n.id)+'" data-region="'+[p.x,p.y,n.width,n.height].join(' ')+'">'+surface(p.x,p.y,n.width,n.height,{accent:color,radius:7})
    body+=icon(iconFor(n.title),p.x+17,p.y+20,C.ink,1.35)
    body+=text(p.x+64,p.y+36,n.titles,{size:20,weight:500,line:25})
    if(n.details.length)body+=text(p.x+20,p.y+36+n.titles.length*25+12,n.details,{size:17,color:C.muted,line:23})
    if(n.decision)body+='<path d="m'+(p.x+n.width-16)+' '+(p.y+13)+' 4 4-4 4-4-4Z" fill="'+C.amber+'" opacity=".9"/>'
    body+='</g>'
  }
  for(const e of layout.routed)for(const label of e.labels) {
    body+='<g data-edge-label="'+xml(e.from+'|'+e.to)+'">'
    if(label.leader)body+='<path d="M'+label.leader[0].join(' ')+'L'+label.leader[1].join(' ')+'" fill="none" stroke="'+C.faint+'" stroke-width="1"/>'
    body+=rect(label.x,label.y,label.width,label.height,C.canvas,C.line,6,'stroke-opacity=".65"')
    const lines=layout.compact?[String(e.number)]:wrap(e.label,174,14.5)
    body+=text(label.x+label.width/2,label.y+(layout.compact?19:20),lines,{size:layout.compact?14:14.5,color:layout.compact?C.cyan:C.muted,weight:layout.compact?500:400,anchor:'middle',line:20})
    body+='</g>'
  }
  body+='</g>'
  let y=offsetY+layout.height+30
  if(layout.compact) {
    const key=legend(entries.filter(e=>e.label),width,y)
    body+=key.body;y+=key.height+24
  }
  if(notes.length){body+=text(54,y+18,notes,{size:16,color:C.muted,line:23});y+=notes.length*23+22}
  const height=y+56
  return {svg:frame(diagram,width,height,body),width,height,nodes:nodes.length}
}
