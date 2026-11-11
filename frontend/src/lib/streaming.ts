/**
 * How a streaming reply's text should be rendered for a given frame.
 *
 * While the model is actively streaming (`streaming === true`) the buffer grows
 * every ~50 ms, so re-running `react-markdown` over the whole growing text on
 * every flush is O(n) per frame and O(n²) over a long reply (see BUG-006).
 * We therefore render lightweight pre-wrapped plain text during the live stream
 * and switch to the full Markdown render only once streaming has finished
 * (completed, stopped or errored), so the final rendered result is identical
 * to the previous Markdown output.
 */
export type StreamContentMode = 'plain' | 'markdown'

export function streamContentMode(streaming: boolean, text: string): StreamContentMode {
  if (streaming && text.length > 0) {
    return 'plain'
  }
  return 'markdown'
}
