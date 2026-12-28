/* Mycelium C ABI v2 -- read side.
 *
 * A handle owns a data root directory; snapshots are named relative to it.
 * Every function returns a status code (MYC_OK on success). JSON results are
 * allocated by the library and must be released with myc_free(). The write
 * door (myc_tick / myc_put_many) is the authoritative Python store
 * (mycelium.world.World) and answers MYC_E_UNSUPPORTED here by design.
 */
#ifndef MYCELIUM_CAPI_H
#define MYCELIUM_CAPI_H

#ifndef MYCELIUM_CAPI
#define MYCELIUM_CAPI 1
#endif

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct MycDb MycDb;

enum {
    MYC_OK = 0,
    MYC_E_HANDLE = 1,
    MYC_E_ARG = 2,
    MYC_E_IO = 3,
    MYC_E_UNSUPPORTED = 4,
    MYC_E_INTERNAL = 5
};

MycDb *myc_open(const char *root);
void myc_close(MycDb *db);

int myc_stats(MycDb *db, const char *name, char **out_json);
int myc_search(MycDb *db, const char *name, const double *query, size_t dim,
               size_t k, const char *where_json, char **out_json);
int myc_verify(MycDb *db, const char *name, char **out_json);

int myc_tick(MycDb *db, unsigned long long tick, const char *state_hash,
             const char *actions_json);
int myc_put_many(MycDb *db, const char *keys_json, const char *payloads_json);

void myc_free(char *text);
const char *myc_last_error(void);

#ifdef __cplusplus
}
#endif

#endif
