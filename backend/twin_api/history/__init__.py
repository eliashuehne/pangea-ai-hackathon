"""Git-style revision history of a project's data (docs/design/revision-history.md).

hashing: canonical forms and SHA-256 hashes of features, trees and commits.
objects: writes and reads of feature versions, blobs and trees.
commits: the write path (record a published revision, commit a patch, refs).
query:   reads (resolve a ref, log, commit, changes, compare, layer at a state).
api:     the HTTP interface under /api/v1/projects/{id}/....
"""
