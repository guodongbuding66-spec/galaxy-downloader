# Local image conversion: queue and ZIP

On the image converter page, choosing files **replaces** the queue by default. Enable **Add selected files instead of replacing the list** to build one batch from several picker selections (also available to keyboard and touch users). Dragging local files into the page always appends. Drops do not open links or traverse folders. The highlighted drop zone confirms only a file drag, not that every image will decode.

A cancelled picker, empty selection or rejected batch does not discard a prior conversion or revoke its download links. A valid queue edit still invalidates stale results. Same-name inputs remain distinct; output filenames are disambiguated. Reorder and remove controls keep keyboard focus on a usable neighboring action, returning to the file picker when the last row is removed. Existing per-image, per-batch and static-format limits are unchanged.

After converting multiple files, the converter shows ZIP serialization progress. Stop interrupts both the current source read and the streaming pack. Completed image links remain valid; **Retry ZIP without converting again** packages the same completed bytes. No partial archive is offered. File settings and the input queue cannot be edited while a job is running.

Design references: [react-dropzone](https://github.com/react-dropzone/react-dropzone) (active drop state and native picker), [Filee](https://github.com/KnifeLemon/Filee) (local batch workflow), and [react-awesome-button](https://github.com/rcaferati/react-awesome-button) (explicit pending/result feedback). These are interaction references, not dependencies; no third-party source was copied. No timed decorative progress: the numeric value comes from the local ZIP writer.
