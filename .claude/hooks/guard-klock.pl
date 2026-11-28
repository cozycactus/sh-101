#!/usr/bin/perl
# SH-101: правило 9 стража guard.sh — KiCad, сборка orig и pytest в synth идут только через замок klock.sh.
# Вход: команда Bash на stdin; GUARD_CWD — каталог команды (может быть пустым); GUARD_ROOT — корень репозитория.
# Выход: имя первого запуска без замка (kicad-cli / Python KiCad / pytest / sc.origboard) или ничего.
# Область — как в mechanical/roland-copper/synth/sc/kicadproc.py:
#   - kicad-cli и Python KiCad — весь репозиторий: каталог запуска внутри него или путь в него в команде;
#   - pytest — только synth: каталог запуска внутри synth или путь в synth среди аргументов;
#   - python -m sc.origboard — всегда.
# Запуском считается первое слово каждого звена цепочки (; && || | & перевод строки, скобки), после обёрток
# (time, nohup, env, caffeinate, timeout …) и присваиваний. Звено, которое начинается с klock.sh, проходит.
# Текст — не запуск: тела heredoc, строки в кавычках из нескольких слов и комментарии вырезаются.
# Переменные, заданные в той же команде (KPY=…; "$KPY" …), подставляются; cd внутри команды учитывается.
# Справочные вызовы проходят без замка: --help, -h, --version, -V и kicad-cli version.
# Чего не видит: bash -c "…", eval, xargs и find -exec; "$(…)" внутри кавычек; heredoc, поданный в bash;
# запуск изнутри скрипта (verify.sh, apply_model_fit.sh, свои .py через обычный python) — видна только сама команда.
# Отладка: GUARD_KLOCK_DEBUG=1 печатает в stderr звено, на котором сработало правило.
use strict;
use warnings;

my $root = $ENV{GUARD_ROOT} // '';
exit 0 if $root eq '';
my $cwd   = $ENV{GUARD_CWD} // '';
my $home  = $ENV{HOME} // '';
my $synth = "$root/mechanical/roland-copper/synth";
my $cmd   = do { local $/; <STDIN> } // '';

sub norm {    # путь без . и .., ссылки не раскрываются
    my ($p) = @_;
    my @o;
    for my $s ( split m{/+}, $p ) {
        next if $s eq '' || $s eq '.';
        if ( $s eq '..' ) { pop @o; next }
        push @o, $s;
    }
    return '/' . join( '/', @o );
}
sub inside { my ( $p, $base ) = @_; return $p eq $base || index( $p, "$base/" ) == 0 }

# --- Разбор кавычек и heredoc. Индексы — позиции в строке команды.
sub heredoc_word {    # $i стоит на «<<»: (слово-ограничитель, индекс после него) или ()
    my ( $s, $i ) = @_;
    return () if substr( $s, $i, 3 ) eq '<<<';
    return () unless substr( $s, $i + 2, 200 ) =~ /^-?[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([A-Za-z_][\w.-]*))/;
    return ( defined $1 ? $1 : defined $2 ? $2 : $3, $i + 2 + $+[0] );
}

sub skip_heredocs {    # $i — сразу после перевода строки: пропустить тела heredoc из @$hd, вернуть индекс после них
    my ( $s, $i, $hd ) = @_;
    my $n = length $s;
    while ( @$hd && $i < $n ) {
        my $j  = index( $s, "\n", $i );
        my $ln = $j < 0 ? substr( $s, $i ) : substr( $s, $i, $j - $i );
        $i = $j < 0 ? $n : $j + 1;
        $ln =~ s/^\t+//;
        shift @$hd if $ln eq $hd->[0];
    }
    return $i;
}

sub end_dq {    # $i — сразу после открывающей ": индекс закрывающей " (или длина строки); $(…) внутри проходится целиком
    my ( $s, $i ) = @_;
    my $n = length $s;
    while ( $i < $n ) {
        my $ch = substr( $s, $i, 1 );
        if ( $ch eq '\\' ) { $i += 2; next }
        return $i if $ch eq '"';
        if ( $ch eq '$' && substr( $s, $i + 1, 1 ) eq '(' ) { $i = end_sub( $s, $i + 2 ); next }
        $i++;
    }
    return $n;
}

sub end_sub {    # $i — сразу после «$(»: индекс после парной «)»; внутри свои кавычки и heredoc
    my ( $s, $i ) = @_;
    my $n     = length $s;
    my $depth = 1;
    my @hd;
    while ( $i < $n ) {
        my $ch = substr( $s, $i, 1 );
        if ( $ch eq '\\' ) { $i += 2; next }
        if ( $ch eq "'" ) { my $j = index( $s, "'", $i + 1 ); $i = $j < 0 ? $n : $j + 1; next }
        if ( $ch eq '"' ) { $i = end_dq( $s, $i + 1 ) + 1; next }
        if ( $ch eq '<' && substr( $s, $i, 2 ) eq '<<' ) {
            my ( $w, $j ) = heredoc_word( $s, $i );
            if ( defined $w ) { push @hd, $w; $i = $j; next }
        }
        if ( $ch eq "\n" && @hd ) { $i = skip_heredocs( $s, $i + 1, \@hd ); next }
        if    ( $ch eq '(' ) { $depth++ }
        elsif ( $ch eq ')' ) { return $i + 1 if --$depth == 0 }
        $i++;
    }
    return $n;
}

my %qv;    # переменные, которым в кавычках присвоена строка из нескольких слов

sub clean {    # команда без текста: heredoc, кавычки, комментарии
    my ($s) = @_;
    my $n   = length $s;
    my $i   = 0;
    my $o   = '';
    my @hd;
    my $word = sub {    # слово в кавычках остаётся словом; текст из нескольких слов заменяется на Q
        my ($w) = @_;
        return $w if $w ne '' && $w !~ /[\s;&|()<>`]/;
        if ( $o =~ /(?:^|[\s;&|(])([A-Za-z_]\w*)=$/ ) {    # NAME="командная строка": запомнить для подстановки
            ( $qv{$1} = $w ) =~ s/[;&|()<>`\n]/ /g;
        }
        return 'Q';
    };
    while ( $i < $n ) {
        my $ch = substr( $s, $i, 1 );
        if ( $ch eq '\\' ) {    # \ + перевод строки склеивает строки; другой экранированный знак — буква слова
            my $nx = $i + 1 < $n ? substr( $s, $i + 1, 1 ) : '';
            $o .= $nx eq "\n" ? '' : ( $nx =~ /[\s;&|()<>`'"#\$]/ ? 'x' : $nx );
            $i += 2;
            next;
        }
        if ( $ch eq "'" ) {
            my $j = index( $s, "'", $i + 1 );
            $j = $n if $j < 0;
            $o .= $word->( substr( $s, $i + 1, $j - $i - 1 ) );
            $i = $j + 1;
            next;
        }
        if ( $ch eq '$' && $i + 1 < $n && substr( $s, $i + 1, 1 ) eq "'" ) {    # $'…'
            my $j = $i + 2;
            while ( $j < $n && substr( $s, $j, 1 ) ne "'" ) { $j += substr( $s, $j, 1 ) eq '\\' ? 2 : 1 }
            $o .= 'Q';
            $i = $j + 1;
            next;
        }
        if ( $ch eq '"' ) {
            my $j = end_dq( $s, $i + 1 );
            $o .= $word->( substr( $s, $i + 1, $j - $i - 1 ) );
            $i = $j + 1;
            next;
        }
        if ( $ch eq '#' && ( $o eq '' || $o =~ /[\s;&|(]$/ ) ) {    # комментарий до конца строки
            my $j = index( $s, "\n", $i );
            $i = $j < 0 ? $n : $j;
            next;
        }
        if ( $ch eq '<' && substr( $s, $i, 3 ) eq '<<<' ) { $o .= ' '; $i += 3; next }
        if ( $ch eq '<' && substr( $s, $i, 2 ) eq '<<' ) {          # heredoc: запомнить слово-ограничитель
            my ( $w, $j ) = heredoc_word( $s, $i );
            if ( defined $w ) { push @hd, $w; $o .= ' '; $i = $j; next }
        }
        if ( $ch eq "\n" && @hd ) {                                  # тела heredoc пропустить
            $o .= "\n";
            $i = skip_heredocs( $s, $i + 1, \@hd );
            next;
        }
        $o .= $ch;
        $i++;
    }
    return $o;
}

my $t = clean($cmd);

# Переменные из той же команды: KPY=…; "$KPY" …   (состояние оболочки между командами не сохраняется)
my %var;
while ( $t =~ /(?:^|[\s;&|(])(?:(?:export|local|readonly)[ \t]+)?([A-Za-z_]\w*)=([^\s;&|()<>]*)/g ) { $var{$1} = $2 }
$var{$_} = $qv{$_} for grep { ( $var{$_} // '' ) eq 'Q' } keys %qv;
for ( 1 .. 3 ) {
    $t =~ s/\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)/my $k = defined $1 ? $1 : $2; exists $var{$k} ? $var{$k} : $&/ge;
}

sub path_of {    # аргумент как путь: абсолютный или от каталога звена
    my ( $w, $cur ) = @_;
    $w =~ s/^--?[\w-]+=// or $w =~ /^-/ and return undef;
    return undef if $w eq '' || $w =~ /[\$`]/;
    return norm($w) if $w =~ m{^/};
    return defined $cur ? norm("$cur/$w") : undef;
}

my @parts = split /(\$\(|\|\||&&|;;|[;|&\n()`])/, $t;
my $cur   = $cwd ne '' ? norm($cwd) : undef;    # каталог звена; undef — неизвестен
my @stack;
for my $k ( 0 .. $#parts ) {
    my $p = $parts[$k];
    if ( $k % 2 ) {
        if    ( $p eq '(' || $p eq '$(' ) { push @stack, $cur }
        elsif ( $p eq ')' && @stack )     { $cur = pop @stack }
        next;
    }
    my @w = grep { length } split /\s+/, $p;

    # обёртки и присваивания перед командой
    my $go = 1;
    while ( @w && $go ) {
        $go = 0;
        if ( $w[0] =~ /^(?:then|do|else|elif|if|while|until|!|\{|nohup|exec|command|builtin)$/ || $w[0] =~ /^[A-Za-z_]\w*=/ ) {
            shift @w;
            $go = 1;
        }
        elsif ( $w[0] =~ m{^(?:.*/)?(?:time|env|caffeinate|nice|ionice|stdbuf|timeout|gtimeout|arch)$} ) {
            shift @w;
            shift @w while @w && ( $w[0] =~ /^-/ || $w[0] =~ /^\d+(?:\.\d+)?[smhd]?$/ || $w[0] =~ /^[A-Za-z_]\w*=/ );
            $go = 1;
        }
    }
    next unless @w;
    my $a = shift @w;
    ( my $b = $a ) =~ s{.*/}{};

    if ( $b eq 'cd' || $b eq 'pushd' ) {
        shift @w if @w && $w[0] eq '--';
        my $d = $w[0];
        if    ( !defined $d )                                 { $cur = $home ne '' ? $home : undef }
        elsif ( $d eq '-' || $d eq 'Q' || $d =~ /[\$`*?\[]/ ) { $cur = undef }
        else {
            $d =~ s{^~(?=/|$)}{$home};
            $cur = $d =~ m{^/} ? norm($d) : defined $cur ? norm("$cur/$d") : undef;
        }
        next;
    }
    if ( $b eq 'popd' ) { $cur = undef; next }

    if ( $b =~ /^(?:bash|sh|zsh|dash)$/ ) {    # bash путь/klock.sh …; bash -c "…" не разбирается
        my $c = 0;
        while ( @w && $w[0] =~ /^-/ ) { $c = 1 if $w[0] =~ /^-[a-z]*c[a-z]*$/; shift @w }
        next if $c || !@w;
        $a = shift @w;
        ( $b = $a ) =~ s{.*/}{};
    }
    next if $b eq 'klock.sh';

    my ( $kind, $class );
    if    ( $b =~ /^kicad-cli(?:-nightly)?$/ )   { ( $kind, $class ) = ( 'kicad-cli',    'K' ) }
    elsif ( $a =~ m{kicad[^/]*\.app/.*python}i ) { ( $kind, $class ) = ( 'Python KiCad', 'K' ) }
    elsif ( $b =~ /^(?:pytest|py\.test)$/ )      { ( $kind, $class ) = ( 'pytest',       'S' ) }
    elsif ( $b =~ /^python[\d.]*$/ ) {
        my @x = @w;
        while (@x) {
            my $o = shift @x;
            my $m;
            if    ( $o eq '-m' )                        { $m = shift @x }
            elsif ( $o =~ /^-m(.+)$/ )                  { $m = $1 }
            elsif ( $o =~ /^-[XW]$/ )                   { shift @x; next }
            elsif ( $o =~ /^-[A-Za-z]+$/ && $o !~ /c/ ) { next }
            else                                        { last }
            $m //= '';
            if    ( $m eq 'pytest' )       { ( $kind, $class ) = ( 'pytest',       'S' ) }
            elsif ( $m eq 'sc.origboard' ) { ( $kind, $class ) = ( 'sc.origboard', 'O' ) }
            last;
        }
    }
    next unless defined $kind;
    next if grep { /^(?:--help|-h|--version|-V)$/ } @w;    # справка и версия файлов не трогают
    next if $kind eq 'kicad-cli' && @w && $w[0] eq 'version';

    my $hit;
    if ( $class eq 'O' ) { $hit = 1 }
    elsif ( $class eq 'K' ) {
        $hit = !defined $cur || inside( $cur, $root ) || grep { $_ eq $root || index( $_, "$root/" ) >= 0 } @w;
    }
    else {
        $hit = ( defined $cur && inside( $cur, $synth ) )
          || ( grep { my $q = path_of( $_, $cur ); defined $q && inside( $q, $synth ) } @w )
          || ( !defined $cur && $t =~ m{roland-copper/synth} );
    }
    if ($hit) {
        print STDERR "$a @w\n" if $ENV{GUARD_KLOCK_DEBUG};    # звено, на котором сработало правило
        print $kind;
        exit 0;
    }
}
exit 0;
