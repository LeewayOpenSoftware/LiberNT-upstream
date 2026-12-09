#define STANDALONE
#include <apitest.h>

extern void func_ChooseFont(void);
extern void func_DialogTitle(void);
extern void func_PickFolders(void);

const struct test winetest_testlist[] =
{
    { "ChooseFont", func_ChooseFont },
    { "DialogTitle", func_DialogTitle },
    { "PickFolders", func_PickFolders },
    { 0, 0 }
};
