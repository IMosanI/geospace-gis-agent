// A late map-view response must not overwrite a newer style or layer revision.
export function mayApplyProject(saved,requested,current) {
 return Boolean(saved?.id&&saved.id===requested&&Number.isInteger(saved.revision)&&(!current||current.id!==saved.id||saved.revision>=current.revision));
}
