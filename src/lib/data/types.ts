import type { Row, TableName } from "../schema.ts";

export type NewRow<K extends TableName> = Omit<Row<K>, "id"> & { id?: string };

export interface Reader {
  /** Optional request-local shared projection for the original layout and home screen. */
  prefetchDashboard?(): Promise<Record<string, unknown>>;
  /** Rows matching every field in `where`. Order is not guaranteed; sort in the caller. */
  list<K extends TableName>(table: K, where?: Partial<Row<K>>): Promise<Row<K>[]>;
}

export interface Writer extends Reader {
  insert<K extends TableName>(table: K, row: NewRow<K>): Promise<Row<K>>;
  update<K extends TableName>(table: K, id: string, patch: Partial<Row<K>>): Promise<void>;
  remove<K extends TableName>(table: K, id: string): Promise<void>;
}

/** A unique constraint was violated (for example a seat already booked). */
export class ConflictError extends Error {}

export async function find<K extends TableName>(db: Reader, table: K, where: Partial<Row<K>>): Promise<Row<K> | undefined> {
  return (await db.list(table, where))[0];
}
