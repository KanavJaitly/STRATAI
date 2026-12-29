const LONGEST_SIDE = 1280
const MAX_BYTES = 650_000 // the API takes 700,000 (workspaces/pit_scouting.py)

const toBlob = (canvas: HTMLCanvasElement, quality: number) =>
  new Promise<Blob | null>((resolve) => { canvas.toBlob(resolve, 'image/jpeg', quality) })

/** A phone photo as a small JPEG in base64. Redrawing it also drops the location phones store inside photos. */
export async function smallPhoto(file: File): Promise<string> {
  const picture = await createImageBitmap(file, { imageOrientation: 'from-image' })
  const scale = Math.min(1, LONGEST_SIDE / Math.max(picture.width, picture.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(picture.width * scale)
  canvas.height = Math.round(picture.height * scale)
  canvas.getContext('2d')!.drawImage(picture, 0, 0, canvas.width, canvas.height)
  picture.close()
  for (const quality of [0.75, 0.55, 0.35]) {
    const blob = await toBlob(canvas, quality)
    if (blob && blob.size <= MAX_BYTES) {
      const bytes = new Uint8Array(await blob.arrayBuffer())
      let binary = ''
      for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
      return btoa(binary)
    }
  }
  throw new Error('This photo could not be made small enough. Take another one.')
}
